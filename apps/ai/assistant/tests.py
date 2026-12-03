"""
The assistant, tested against the real ERP API in-process (no network, no API key): the model is a script.

What these prove: every tool calls a route that exists and is accepted; the user's permissions, the company and a
module switched off are honoured; a change waits for approval and is made only after it (never on reject); the saved
history stays valid for the model API; one user cannot reach another's conversation; and the streaming part keeps the
company scope that the middleware has already closed by the time it runs.
"""
import copy
import json
from decimal import Decimal as D
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.accounts.models import User
from apps.core.accounts.services import issue_tokens
from apps.core.system.services import ModuleService
from apps.finance.expenses.models import Expense, ExpenseCategory
from apps.finance.payments.models import MoneyAccount
from apps.commerce.sales.services import SalesService
from apps.scm.purchases.models import PurchaseOrder, Supplier
from common.tenancy import DEFAULT_ORGANIZATION_ID, current_organization
from common.testing import add_stock, api, make_customer, make_organization, make_product, make_user, make_warehouse

from . import tools as toolbox
from .history import for_api, ui_messages
from .context import SessionContext, build_context
from .gateway import GatewayError, InProcessGateway
from .llm import LLMError
from .models import Conversation, Message, PendingAction


# ───────────────────────────────────────── a model that follows a script ─────────────────────────────────────────

def say(text):
    return [{'type': 'text', 'text': text}]


def call(name, args=None, use_id='toolu_1', text=''):
    return [*say(text)] * bool(text) + [{'type': 'tool_use', 'id': use_id, 'name': name, 'input': args or {}}]


class ScriptedLLM:
    """Plays one scripted answer (a list of content blocks) per model call, and records what it was sent."""

    def __init__(self, *turns, fail=None):
        self.turns, self.calls, self.fail = list(turns), [], fail

    def stream(self, *, system, tools, messages):
        self.calls.append({'system': system, 'tools': tools, 'messages': copy.deepcopy(messages)})
        if self.fail:
            raise self.fail
        blocks = self.turns.pop(0)
        for block in blocks:
            if block['type'] == 'text':
                for word in block['text'].split(' '):
                    yield 'text', word + ' '
        yield 'final', {'content': blocks, 'stop_reason': 'tool_use' if any(b['type'] == 'tool_use' for b in blocks) else 'end_turn'}


def read(response):
    """The events of a streamed answer."""
    body = b''.join(response.streaming_content).decode()
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith('data: ')]


def text_of(events):
    return ''.join(e['text'] for e in events if e['type'] == 'token').strip()


def gateway_for(user):
    token = issue_tokens(user, current_organization())['access']
    return InProcessGateway(token, 'testserver')


def assert_valid_history(test, messages):
    """The model API needs every tool_use answered by a tool_result in the NEXT message, and nothing else answered."""
    for i, message in enumerate(messages):
        used = [b['id'] for b in message['content'] if b['type'] == 'tool_use']
        if not used:
            continue
        test.assertLess(i + 1, len(messages), 'a tool call with no following message')
        answered = [b['tool_use_id'] for b in messages[i + 1]['content'] if b['type'] == 'tool_result']
        test.assertEqual(sorted(used), sorted(answered), f'message {i}: tool calls and results differ')


def stored(conversation):
    return [{'role': m.role, 'content': m.content} for m in conversation.messages.all()]


# ───────────────────────────────────────────── shared fixtures ─────────────────────────────────────────────

class AssistantTestCase(TestCase):

    def setUp(self):
        self.admin = make_user('admin@test.com', superuser=True)
        self.shop = make_warehouse('SHOP')
        self.product = make_product()
        add_stock(self.product, self.shop, 50)
        self.customer = make_customer()
        order = SalesService.create_order(self.customer.id, self.shop.id, [{'product_id': self.product.id, 'quantity': 4}],
                                          self.admin)
        SalesService.confirm_order(order.id, self.admin)
        self.order = order
        self.supplier = Supplier.objects.create(supplier_code='S1', company_name='Supplier', phone='01711000001')
        self.po = PurchaseOrder.objects.create(po_number='PO-0001', supplier=self.supplier, warehouse=self.shop)
        self.cash = MoneyAccount.objects.create(code='CASH', name='Shop cash', type='cash', warehouse=self.shop)
        self.rent = ExpenseCategory.objects.create(name='Rent')

        # the answer is streamed AFTER the view returns, so the stand-in model must stay in place for the whole test
        patcher = mock.patch('apps.ai.assistant.llm.get_llm')
        self.get_llm = patcher.start()
        self.addCleanup(mock.patch.stopall)

    def chat(self, user, llm, message='hello', conversation_id=None):
        self.get_llm.return_value = llm
        body = {'message': message, **({'conversation_id': str(conversation_id)} if conversation_id else {})}
        return api(user).post('/api/v1/assistant/chat/', body, format='json')

    def resume(self, user, llm, conversation_id, approved):
        self.get_llm.return_value = llm
        return api(user).post('/api/v1/assistant/chat/resume/',
                              {'conversation_id': str(conversation_id), 'approved': approved}, format='json')


# ─────────────────────────────────────────────────── tools ───────────────────────────────────────────────────

class ToolTableTests(AssistantTestCase):

    def test_every_tool_points_at_a_real_route_with_a_valid_schema(self):
        names = [t.name for t in toolbox.TOOLS]
        self.assertEqual(len(names), len(set(names)))
        for tool in toolbox.TOOLS:
            toolbox.requirements(tool.name)                     # raises LookupError when the path matches no route
            schema = tool.input_schema()
            json.dumps(tool.definition())
            self.assertTrue(set(schema.get('required', [])) <= set(schema['properties']), tool.name)
        self.assertEqual(toolbox.WRITE_TOOL_NAMES, {'create_purchase_order', 'record_expense'})

    def test_modules_and_permissions_are_read_from_the_routes(self):
        self.assertEqual(toolbox.requirements('list_payroll_runs'), (('payroll',), 'payroll.runs.view'))
        self.assertEqual(toolbox.requirements('get_customer_dues'), (('sales',), 'sales.collections.customer_dues'))
        self.assertEqual(toolbox.requirements('record_expense'), (('expenses',), 'expenses.expenses.create'))

    def test_every_read_tool_works_against_the_real_api_as_admin(self):
        gateway, ctx = gateway_for(self.admin), build_context(self.admin)
        accounts = gateway.get('/accounting/accounts/')
        account = (accounts['results'] if isinstance(accounts, dict) else accounts)[0]['id']
        args = {
            'search_products': {'query': 'P'}, 'get_stock_levels': {'warehouse_id': str(self.shop.id)},
            'get_low_stock_alerts': {}, 'list_warehouses': {},
            'list_sales_orders': {'query': 'SO'}, 'get_sales_order': {'order_id': str(self.order.id)},
            'search_customers': {'query': 'C'}, 'get_customer_statement': {'customer_id': str(self.customer.id)},
            'get_customer_dues': {}, 'get_customer_due_orders': {'customer_id': str(self.customer.id)},
            'list_collections': {'today': True}, 'get_collections_today': {},
            'list_purchase_orders': {}, 'get_purchase_order': {'po_id': str(self.po.id)}, 'search_suppliers': {},
            'list_money_accounts': {'account_type': 'cash'}, 'get_cash_balances': {},
            'get_cash_book': {'account_id': str(self.cash.id)},
            'list_expenses': {'status': 'posted', 'date_from': '2000-01-01', 'date_to': '2100-01-01'},
            'list_expense_categories': {},
            'list_ledger_accounts': {'account_type': 'asset'}, 'get_account_ledger': {'account_id': account},
            'list_journal_entries': {'date_from': '2000-01-01'},
            'list_employees': {'status': 'active'}, 'get_attendance': {'date_from': '2000-01-01'},
            'list_leave_requests': {}, 'list_payroll_runs': {}, 'list_payslips': {}, 'list_salary_advances': {},
        }
        reads = {t.name for t in toolbox.TOOLS if not t.write and t.name != 'get_report'}
        self.assertEqual(set(args), reads, 'a new read tool needs a call here')
        for name, tool_args in args.items():
            text, is_error = toolbox.execute(toolbox.BY_NAME[name], tool_args, gateway, ctx)
            self.assertFalse(is_error, f'{name}: {text}')

    def test_every_report_the_admin_may_open_can_be_fetched(self):
        gateway, ctx = gateway_for(self.admin), build_context(self.admin)
        self.assertGreaterEqual(len(ctx.report_slugs), 10)
        self.assertIn('cash-balances', ctx.report_slugs)        # not under /reports/: the catalog path is used
        for slug in sorted(ctx.report_slugs):
            text, is_error = toolbox.execute(toolbox.BY_NAME['get_report'], {'report': slug}, gateway, ctx)
            self.assertFalse(is_error, f'{slug}: {text}')

    def test_a_report_must_be_one_the_user_may_open(self):
        seller = make_user('sales@test.com', role='sales')
        ctx = build_context(seller)
        self.assertNotIn('trial-balance', ctx.report_slugs)
        text, is_error = toolbox.execute(toolbox.BY_NAME['get_report'], {'report': 'trial-balance'}, gateway_for(seller), ctx)
        self.assertTrue(is_error)
        self.assertIn('not permitted', text)

    def test_ids_cannot_be_used_to_reach_other_urls(self):
        gateway, ctx = gateway_for(self.admin), build_context(self.admin)
        for evil in ('../../auth/users', '1/../../auth/users', 'abc', '/auth/users/'):
            text, is_error = toolbox.execute(toolbox.BY_NAME['get_sales_order'], {'order_id': evil}, gateway, ctx)
            self.assertTrue(is_error, evil)
            self.assertIn('must be an id', text)

    def test_a_tool_that_is_given_a_real_but_unknown_id_says_not_found(self):
        text, is_error = toolbox.execute(toolbox.BY_NAME['get_sales_order'], {'order_id': '00000000-0000-0000-0000-0000000000aa'},
                                         gateway_for(self.admin), build_context(self.admin))
        self.assertTrue(is_error)
        self.assertIn('Not found', text)

    def test_customer_dues_total_covers_everyone_and_lists_are_trimmed(self):
        for i in range(30):
            c = make_customer(f'D{i}')
            o = SalesService.create_order(c.id, self.shop.id, [{'product_id': self.product.id, 'quantity': 1}], self.admin)
            SalesService.confirm_order(o.id, self.admin)
        text, is_error = toolbox.execute(toolbox.BY_NAME['get_customer_dues'], {}, gateway_for(self.admin), build_context(self.admin))
        data = json.loads(text)
        self.assertFalse(is_error)
        self.assertEqual((data['customers_with_due'], data['showing'], data['has_more']), (31, 25, True))
        self.assertGreater(D(data['total_due']), D('30'))

    def test_offered_tools_follow_the_role_the_modules_and_the_feature(self):
        def offered(user):
            ctx = build_context(user)
            return {t.name for t in toolbox.offered(user, ctx, ModuleService.enabled_map())}

        seller = offered(make_user('sales@test.com', role='sales'))
        self.assertIn('get_customer_dues', seller)
        self.assertFalse({'list_payroll_runs', 'get_cash_book', 'list_journal_entries', 'record_expense'} & seller)

        self.assertTrue({'list_payroll_runs', 'record_expense', 'create_purchase_order'} <= offered(self.admin))

        api(self.admin).patch('/api/v1/system/modules/payroll/', {'enabled': False}, format='json')
        self.assertNotIn('list_payroll_runs', offered(self.admin))

        api(self.admin).patch('/api/v1/system/features/assistant.allow_changes/', {'enabled': False}, format='json')
        after = offered(self.admin)
        self.assertFalse({'record_expense', 'create_purchase_order'} & after)
        self.assertIn('list_expenses', after)


# ──────────────────────────────────────────────── gateway ────────────────────────────────────────────────────

class GatewayTests(AssistantTestCase):

    def test_the_api_decides_permission_module_and_existence(self):
        seller = gateway_for(make_user('sales@test.com', role='sales'))
        with self.assertRaises(GatewayError) as forbidden:
            seller.get('/payroll/runs/')
        self.assertEqual(forbidden.exception.status_code, 403)
        self.assertIn('permission', str(forbidden.exception))

        api(self.admin).patch('/api/v1/system/modules/expenses/', {'enabled': False}, format='json')
        with self.assertRaises(GatewayError) as off:
            gateway_for(self.admin).get('/expenses/')
        self.assertIn('switched off', str(off.exception))

    def test_the_callers_time_zone_survives_an_inner_call(self):
        timezone.activate('Asia/Dhaka')
        try:
            gateway_for(self.admin).get('/warehouses/')
            self.assertEqual(timezone.get_current_timezone_name(), 'Asia/Dhaka')
        finally:
            timezone.deactivate()


# ─────────────────────────────────────────────── the context ───────────────────────────────────────────────

class ContextTests(AssistantTestCase):

    def test_context_names_the_company_user_modules_and_reports(self):
        api(self.admin).patch('/api/v1/system/modules/manufacturing/', {'enabled': False}, format='json')
        ctx = build_context(self.admin)
        self.assertEqual(ctx.company, current_organization().name)
        self.assertIn('manufacturing', ctx.modules_off)
        self.assertIn('sales', ctx.modules_on)
        self.assertNotIn('assistant', ctx.modules_on + ctx.modules_off)          # not part of what the company does
        text = ctx.render()
        self.assertIn('Switched OFF', text)
        self.assertIn('company administrator', text)
        self.assertIn('trial-balance', text)

    def test_the_context_reaches_the_model_with_the_tools_offered(self):
        llm = ScriptedLLM(say('Hi there'))
        events = read(self.chat(self.admin, llm, 'hi'))
        self.assertEqual(text_of(events), 'Hi there')
        system, tools = llm.calls[0]['system'], {t['name'] for t in llm.calls[0]['tools']}
        self.assertIn(current_organization().name, system)
        self.assertIn('get_customer_dues', tools)
        self.assertEqual(events[-1]['type'], 'done')

    def test_default_context_renders_without_a_company(self):
        self.assertIn('Currency', SessionContext().render())


# ───────────────────────────────────────────────── chatting ──────────────────────────────────────────────────

class ChatTests(AssistantTestCase):

    def test_a_question_runs_read_tools_and_streams_the_answer(self):
        llm = ScriptedLLM(call('get_customer_dues', text='Let me look. '), say('Customer C1 owes 200.'))
        events = read(self.chat(self.admin, llm, 'who owes?'))
        kinds = [e['type'] for e in events]
        self.assertEqual((kinds[-1], 'tool' in kinds), ('done', True))
        self.assertEqual([e['name'] for e in events if e['type'] == 'tool'], ['get_customer_dues'])
        self.assertIn('Customer C1 owes 200.', text_of(events))
        # the tool result the model saw is the real dues list
        result = llm.calls[1]['messages'][-1]['content'][0]
        self.assertEqual(result['type'], 'tool_result')
        self.assertEqual(json.loads(result['content'])['customers_with_due'], 1)

        conversation = Conversation.objects.get()
        self.assertEqual(conversation.title, 'who owes?')
        assert_valid_history(self, stored(conversation))
        self.assertEqual([m.role for m in conversation.messages.all()], ['user', 'assistant', 'user', 'assistant'])

    def test_saves_made_while_streaming_belong_to_the_users_company(self):
        # the stream is written after TenantMiddleware has closed the company scope: it must open it again
        read(self.chat(self.admin, ScriptedLLM(say('ok')), 'hi'))
        conversation = Conversation.objects.get()
        self.assertEqual(conversation.organization_id, DEFAULT_ORGANIZATION_ID)
        for model in (Message,):
            self.assertEqual(set(model._base_manager.values_list('organization_id', flat=True)), {DEFAULT_ORGANIZATION_ID})

    def test_a_follow_up_continues_the_same_conversation(self):
        first = ScriptedLLM(say('One.'))
        read(self.chat(self.admin, first, 'first'))
        conversation = Conversation.objects.get()
        second = ScriptedLLM(say('Two.'))
        read(self.chat(self.admin, second, 'second', conversation.id))
        self.assertEqual(Conversation.objects.count(), 1)
        sent = second.calls[0]['messages']
        self.assertEqual([m['role'] for m in sent], ['user', 'assistant', 'user'])      # the model remembers

    def test_a_change_waits_for_approval_and_is_made_only_after_it(self):
        args = {'category_id': str(self.rent.id), 'amount': '1500.00', 'method': 'cash', 'payee': 'Truck Co', 'notes': 'freight'}
        llm = ScriptedLLM(call('record_expense', args, 'toolu_w'), say('Recorded it.'))
        events = read(self.chat(self.admin, llm, 'log freight 1500'))
        self.assertEqual(events[-1]['type'], 'approval')
        self.assertEqual(events[-1]['calls'][0]['name'], 'record_expense')
        self.assertEqual(Expense.objects.count(), 0)                                    # nothing yet
        conversation = Conversation.objects.get()
        action = PendingAction.objects.get()
        self.assertEqual((action.status, action.is_write), ('pending', True))

        events2 = read(self.resume(self.admin, llm, conversation.id, True))
        expense = Expense.objects.get()
        self.assertEqual((expense.amount, expense.payee, expense.status, expense.category_id),
                         (D('1500.00'), 'Truck Co', 'posted', self.rent.id))
        self.assertEqual(expense.created_by_id, self.admin.id)                          # made as the signed-in user
        self.assertEqual(events2[-1]['type'], 'done')
        self.assertIn('Recorded it.', text_of(events2))
        action.refresh_from_db()
        self.assertEqual(action.status, 'approved')
        assert_valid_history(self, stored(conversation))
        self.assertEqual(llm.calls[1]['messages'][-1]['content'][0]['tool_use_id'], 'toolu_w')

    def test_the_arguments_that_run_are_the_stored_ones(self):
        args = {'category_id': str(self.rent.id), 'amount': '10.00', 'method': 'cash'}
        llm = ScriptedLLM(call('record_expense', args), say('done'))
        read(self.chat(self.admin, llm, 'x'))
        conversation = Conversation.objects.get()
        # the browser can only say yes or no: extra fields are ignored
        self.get_llm.return_value = llm
        read(api(self.admin).post('/api/v1/assistant/chat/resume/', {
            'conversation_id': str(conversation.id), 'approved': True, 'amount': '99999.00'}, format='json'))
        self.assertEqual(Expense.objects.get().amount, D('10.00'))

    def test_a_rejected_change_is_never_made_and_the_model_is_told(self):
        args = {'category_id': str(self.rent.id), 'amount': '50.00', 'method': 'cash'}
        llm = ScriptedLLM(call('record_expense', args, 'toolu_w'), say('Okay, not recorded.'))
        read(self.chat(self.admin, llm, 'x'))
        conversation = Conversation.objects.get()
        events = read(self.resume(self.admin, llm, conversation.id, False))
        self.assertEqual(Expense.objects.count(), 0)
        self.assertIn('Okay, not recorded.', text_of(events))
        result = llm.calls[1]['messages'][-1]['content'][0]
        self.assertTrue(result['is_error'])
        self.assertIn('rejected', result['content'])
        self.assertEqual(PendingAction.objects.get().status, 'rejected')
        assert_valid_history(self, stored(conversation))

    def test_reads_batched_with_a_write_are_answered_too(self):
        batch = [{'type': 'tool_use', 'id': 'r1', 'name': 'list_warehouses', 'input': {}},
                 {'type': 'tool_use', 'id': 'w1', 'name': 'record_expense',
                  'input': {'category_id': str(self.rent.id), 'amount': '5.00', 'method': 'cash'}}]
        llm = ScriptedLLM(batch, say('Done.'))
        events = read(self.chat(self.admin, llm, 'x'))
        self.assertEqual([c['name'] for c in events[-1]['calls']], ['record_expense'])     # only the change is shown
        conversation = Conversation.objects.get()
        read(self.resume(self.admin, llm, conversation.id, True))
        answered = {b['tool_use_id'] for b in llm.calls[1]['messages'][-1]['content']}
        self.assertEqual(answered, {'r1', 'w1'})
        assert_valid_history(self, stored(conversation))

    def test_going_on_without_deciding_counts_as_a_rejection(self):
        args = {'category_id': str(self.rent.id), 'amount': '5.00', 'method': 'cash'}
        read(self.chat(self.admin, ScriptedLLM(call('record_expense', args, 'w1')), 'log it'))
        conversation = Conversation.objects.get()
        llm = ScriptedLLM(say('Sure, something else.'))
        events = read(self.chat(self.admin, llm, 'never mind, show stock', conversation.id))
        self.assertEqual(events[-1]['type'], 'done')
        self.assertEqual(Expense.objects.count(), 0)
        self.assertEqual(PendingAction.objects.get().status, 'rejected')
        assert_valid_history(self, stored(conversation))
        assert_valid_history(self, llm.calls[0]['messages'])

    def test_resume_with_nothing_waiting_is_an_error(self):
        read(self.chat(self.admin, ScriptedLLM(say('hi')), 'hi'))
        events = read(self.resume(self.admin, ScriptedLLM(), Conversation.objects.get().id, True))
        self.assertEqual(events[-1]['type'], 'error')

    def test_a_failed_change_is_reported_to_the_model_not_hidden(self):
        args = {'category_id': '00000000-0000-0000-0000-0000000000aa', 'amount': '5.00', 'method': 'cash'}
        llm = ScriptedLLM(call('record_expense', args, 'w1'), say('It failed.'))
        read(self.chat(self.admin, llm, 'x'))
        read(self.resume(self.admin, llm, Conversation.objects.get().id, True))
        self.assertEqual(PendingAction.objects.get().status, 'failed')
        self.assertTrue(llm.calls[1]['messages'][-1]['content'][0]['is_error'])

    def test_a_seller_cannot_use_a_payroll_tool_the_model_invents(self):
        seller = make_user('sales@test.com', role='sales')
        llm = ScriptedLLM(call('list_payroll_runs'), say('I cannot see payroll.'))
        events = read(self.chat(seller, llm))
        self.assertNotIn('list_payroll_runs', {t['name'] for t in llm.calls[0]['tools']})
        result = json.loads(llm.calls[1]['messages'][-1]['content'][0]['content'])
        self.assertIn('error', result)
        self.assertEqual(events[-1]['type'], 'done')

    def test_the_model_cannot_call_a_change_when_changes_are_switched_off(self):
        api(self.admin).patch('/api/v1/system/features/assistant.allow_changes/', {'enabled': False}, format='json')
        args = {'category_id': str(self.rent.id), 'amount': '5.00', 'method': 'cash'}
        llm = ScriptedLLM(call('record_expense', args), say('Not allowed.'))
        events = read(self.chat(self.admin, llm))
        self.assertNotIn('approval', [e['type'] for e in events])
        self.assertEqual(Expense.objects.count(), 0)
        self.assertIn('Changes are switched off', llm.calls[0]['system'])

    @override_settings(ASSISTANT_MAX_STEPS=2)
    def test_it_stops_looping_and_answers_without_tools(self):
        llm = ScriptedLLM(call('list_warehouses', use_id='a'), call('list_warehouses', use_id='b'), say('Here is what I have.'))
        events = read(self.chat(self.admin, llm))
        self.assertEqual(llm.calls[-1]['tools'], [])
        self.assertIn('Here is what I have.', text_of(events))
        assert_valid_history(self, stored(Conversation.objects.get()))

    def test_a_model_failure_shows_an_error_and_saves_no_half_turn(self):
        events = read(self.chat(self.admin, ScriptedLLM(fail=LLMError('The assistant is busy right now.'))))
        self.assertEqual(events[-1], {'type': 'error', 'message': 'The assistant is busy right now.'})
        self.assertEqual(Message.objects.count(), 0)

    @override_settings(ANTHROPIC_API_KEY='')
    def test_without_a_key_the_answer_is_an_error_not_a_crash(self):
        mock.patch.stopall()                                    # the real get_llm, which finds no key
        events = read(api(self.admin).post('/api/v1/assistant/chat/', {'message': 'hi'}, format='json'))
        self.assertEqual(events[-1]['type'], 'error')
        self.assertIn('ANTHROPIC_API_KEY', events[-1]['message'])
        status = api(self.admin).get('/api/v1/assistant/status/').data
        self.assertFalse(status['configured'])

    def test_a_bad_message_is_refused_before_anything_is_saved(self):
        self.assertEqual(api(self.admin).post('/api/v1/assistant/chat/', {'message': ''}, format='json').status_code, 400)
        self.assertEqual(api(self.admin).post('/api/v1/assistant/chat/', {'message': 'x' * 4001}, format='json').status_code, 400)
        self.assertEqual(Conversation.objects.count(), 0)


# ───────────────────────────────────────── who may reach what ─────────────────────────────────────────

class AccessTests(AssistantTestCase):

    def test_nobody_can_open_or_continue_someone_elses_conversation(self):
        seller = make_user('sales@test.com', role='sales')
        read(self.chat(seller, ScriptedLLM(say('mine')), 'my private question'))
        mine = Conversation.objects.get()
        other = make_user('acc@test.com', role='accountant')
        for client in (api(other), api(self.admin)):                    # not even an admin: it may hold payroll answers
            self.assertEqual(client.get(f'/api/v1/assistant/conversations/{mine.id}/').status_code, 404)
            self.assertEqual(client.delete(f'/api/v1/assistant/conversations/{mine.id}/').status_code, 404)
            self.assertEqual(client.get('/api/v1/assistant/conversations/').data, [])
        self.assertEqual(self.chat(other, ScriptedLLM(say('x')), 'hi', mine.id).status_code, 404)
        self.assertEqual(self.resume(other, ScriptedLLM(), mine.id, True).status_code, 404)
        self.assertEqual(api(make_user('x@test.com', role='sales')).get('/api/v1/assistant/conversations/not-an-id/').status_code, 404)
        self.assertEqual(len(api(seller).get('/api/v1/assistant/conversations/').data), 1)

    def test_another_company_cannot_see_it_either(self):
        read(self.chat(self.admin, ScriptedLLM(say('mine')), 'secret'))
        conversation = Conversation.objects.get()
        other_org = make_organization('Other company', 'boss@other.test')
        boss = User.objects.get(email='boss@other.test')
        self.assertEqual(api(boss, other_org).get(f'/api/v1/assistant/conversations/{conversation.id}/').status_code, 404)

    def test_customer_and_vendor_logins_are_refused(self):
        for kind in ('customer', 'vendor'):
            user = make_user(f'{kind}@test.com', user_type=kind)
            self.assertEqual(api(user).post('/api/v1/assistant/chat/', {'message': 'hi'}, format='json').status_code, 403, kind)
            self.assertEqual(api(user).get('/api/v1/assistant/status/').status_code, 403, kind)

    def test_every_staff_role_may_chat_by_default_and_an_admin_can_narrow_it(self):
        for role in ('sales', 'accountant', 'hr'):
            user = make_user(f'{role}@test.com', role=role)
            self.assertEqual(api(user).get('/api/v1/assistant/status/').status_code, 200, role)
        # a role with no groups at all gets nothing
        from apps.core.accounts.models import Role
        bare = make_user('bare@test.com', role='bare-role')
        Role.objects.get(name='bare-role').groups.clear()
        from apps.core.accounts.models import AccessGroup
        AccessGroup.objects.filter(for_everyone=True).update(permissions=[])
        self.assertEqual(api(bare).get('/api/v1/assistant/status/').status_code, 403)

    def test_upgrading_an_existing_company_gives_everyone_the_assistant(self):
        from importlib import import_module

        from django.apps import apps as django_apps
        from apps.core.accounts.models import AccessGroup
        everyone = AccessGroup.objects.get(for_everyone=True)
        everyone.permissions = [c for c in everyone.permissions if not c.startswith('assistant.')]
        everyone.save()
        seller = make_user('sales@test.com', role='sales')
        self.assertEqual(api(seller).get('/api/v1/assistant/status/').status_code, 403)

        import_module('apps.ai.assistant.migrations.0002_everyone_may_use_the_assistant').grant(django_apps, None)
        self.assertEqual(api(make_user('sales2@test.com', role='sales')).get('/api/v1/assistant/status/').status_code, 200)

    def test_the_whole_assistant_is_off_when_its_module_is_off(self):
        api(self.admin).patch('/api/v1/system/modules/assistant/', {'enabled': False}, format='json')
        response = api(self.admin).post('/api/v1/assistant/chat/', {'message': 'hi'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(api(self.admin).get('/api/v1/assistant/status/').status_code, 403)

    def test_status_says_whether_changes_are_allowed(self):
        self.assertTrue(api(self.admin).get('/api/v1/assistant/status/').data['changes_allowed'])
        api(self.admin).patch('/api/v1/system/features/assistant.allow_changes/', {'enabled': False}, format='json')
        self.assertFalse(api(self.admin).get('/api/v1/assistant/status/').data['changes_allowed'])


# ─────────────────────────────────────────── history and display ───────────────────────────────────────────

class HistoryTests(AssistantTestCase):

    def test_the_conversation_can_be_reopened_with_its_pending_change(self):
        args = {'category_id': str(self.rent.id), 'amount': '5.00', 'method': 'cash'}
        read(self.chat(self.admin, ScriptedLLM(call('list_warehouses', use_id='r1', text='Checking. '),
                                               call('record_expense', args, 'w1', text='Proposing. ')), 'log it'))
        conversation = Conversation.objects.get()
        data = api(self.admin).get(f'/api/v1/assistant/conversations/{conversation.id}/').data
        self.assertEqual([m['role'] for m in data['messages']], ['user', 'assistant'])      # ONE answer bubble
        self.assertIn('Checking.', data['messages'][1]['text'])
        self.assertEqual(data['messages'][1]['tools'], ['list_warehouses', 'record_expense'])
        self.assertEqual([p['name'] for p in data['pending']], ['record_expense'])
        self.assertEqual(api(self.admin).delete(f'/api/v1/assistant/conversations/{conversation.id}/').status_code, 204)
        self.assertEqual(Message.objects.count(), 0)

    def test_the_history_sent_is_capped_never_starts_at_a_tool_result_and_old_results_are_shortened(self):
        big = 'x' * 10000
        history = []
        for i in range(30):
            history += [
                {'role': 'user', 'content': [{'type': 'text', 'text': f'q{i}'}]},
                {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': f't{i}', 'name': 'list_warehouses', 'input': {}}]},
                {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': f't{i}', 'content': big}]},
                {'role': 'assistant', 'content': [{'type': 'text', 'text': f'a{i}'}]},
            ]
        with override_settings(ASSISTANT_HISTORY_MESSAGES=10):
            sent = for_api(history)
        self.assertLessEqual(len(sent), 10)
        self.assertEqual(sent[0]['role'], 'user')
        self.assertEqual(sent[0]['content'][0]['type'], 'text')                  # a question, not a stranded result
        assert_valid_history(self, sent)
        old = next(b for m in sent[:-4] for b in m['content'] if b['type'] == 'tool_result')
        self.assertLess(len(old['content']), 3100)
        self.assertEqual(len(history[2]['content'][0]['content']), 10000)        # the stored history is untouched

    def test_ui_messages_hides_tool_results_and_merges_steps(self):
        conversation = Conversation.objects.create(user=self.admin)
        for seq, (role, content) in enumerate([
            ('user', [{'type': 'text', 'text': 'q'}]),
            ('assistant', [{'type': 'text', 'text': 'A '}, {'type': 'tool_use', 'id': 't', 'name': 'get_cash_balances', 'input': {}}]),
            ('user', [{'type': 'tool_result', 'tool_use_id': 't', 'content': '{}'}]),
            ('assistant', [{'type': 'text', 'text': 'B'}]),
        ], 1):
            Message.objects.create(conversation=conversation, seq=seq, role=role, content=content)
        self.assertEqual(ui_messages(conversation), [
            {'role': 'user', 'text': 'q', 'tools': []},
            {'role': 'assistant', 'text': 'A B', 'tools': ['get_cash_balances']},
        ])


# ───────────────────────────────────────────── the seams ─────────────────────────────────────────────

class ModularityTests(AssistantTestCase):

    def test_the_provider_is_a_setting_and_an_unknown_one_is_just_not_set_up(self):
        from . import llm as llm_module
        mock.patch.stopall()                                              # the real provider lookup
        with override_settings(ASSISTANT_PROVIDER='no-such-provider'):
            self.assertFalse(llm_module.configured())
            with self.assertRaises(llm_module.LLMNotConfigured) as caught:
                llm_module.get_llm()
            self.assertIn('anthropic', str(caught.exception))             # it says what is available
        events = read(api(self.admin).post('/api/v1/assistant/chat/', {'message': 'hi'}, format='json'))
        self.assertEqual(events[-1]['type'], 'error')

    def test_a_new_provider_is_one_class_and_a_setting(self):
        from . import llm as llm_module
        mock.patch.stopall()

        class Echo:                                                       # what a provider has to be
            name = 'echo'

            @classmethod
            def configured(cls):
                return True

            @classmethod
            def from_settings(cls):
                return ScriptedLLM(say('Echo provider here.'))

        llm_module.register_provider('echo', Echo)
        self.addCleanup(llm_module.PROVIDERS.pop, 'echo')
        with override_settings(ASSISTANT_PROVIDER='echo'):
            self.assertTrue(llm_module.configured())
            status = api(self.admin).get('/api/v1/assistant/status/').data
            events = read(api(self.admin).post('/api/v1/assistant/chat/', {'message': 'hi'}, format='json'))
        self.assertTrue(status['configured'])
        self.assertEqual(text_of(events), 'Echo provider here.')

    def test_the_session_is_built_once_per_request_not_once_per_step(self):
        from .session import Session
        with mock.patch.object(Session, 'build', wraps=Session.build) as build:
            llm = ScriptedLLM(call('list_warehouses', use_id='a'), call('get_cash_balances', use_id='b'), say('Done.'))
            read(self.chat(self.admin, llm, 'two tool rounds'))
            self.assertEqual(build.call_count, 1)

            args = {'category_id': str(self.rent.id), 'amount': '5.00', 'method': 'cash'}
            read(self.chat(self.admin, ScriptedLLM(call('record_expense', args, 'w1')), 'log it'))
            build.reset_mock()
            read(self.resume(self.admin, ScriptedLLM(say('Recorded.')), Conversation.objects.latest('created_at').id, True))
            self.assertEqual(build.call_count, 1)                         # approving + the next model call: still one

    def test_the_report_tool_is_offered_only_to_someone_who_may_open_a_report(self):
        def offered(user):
            ctx = build_context(user)
            return {t.name for t in toolbox.offered(user, ctx, ModuleService.enabled_map())}

        self.assertIn('get_report', offered(self.admin))
        from apps.core.accounts.models import AccessGroup, Role
        bare = make_user('bare@test.com', role='bare-role')
        Role.objects.get(name='bare-role').groups.clear()
        AccessGroup.objects.filter(for_everyone=True).update(permissions=['assistant.chat.view', 'assistant.chat.create'])
        self.assertNotIn('get_report', offered(bare))

    def test_the_tool_list_is_stable_and_split_by_area(self):
        from .tools import accounting, due_collection, inventory, money, payroll, people, purchasing, reports, sales
        areas = (inventory, sales, due_collection, purchasing, money, accounting, people, payroll, reports)
        self.assertEqual([t.name for t in toolbox.TOOLS], [t.name for m in areas for t in m.TOOLS])
        self.assertEqual(len(toolbox.TOOLS), 32)
        self.assertEqual({t.name for m in (purchasing, money) for t in m.TOOLS if t.write}, toolbox.WRITE_TOOL_NAMES)
