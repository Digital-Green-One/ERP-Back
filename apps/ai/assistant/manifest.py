from apps.core.system.registry import Entity, Feature, Module, register

register(
    Module('assistant', 'AI assistant', domain='ai',
           description='Ask questions about the company\'s data in plain language (stock, sales, dues, cash, people, '
                       'books). It sees only what the signed-in user may see.'),
    Feature('assistant.allow_changes', 'Assistant may propose changes',
            description='The assistant can prepare a purchase order or an expense for the user to approve. '
                        'Off = it only answers questions.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('assistant.chat', 'AI assistant'),
)
