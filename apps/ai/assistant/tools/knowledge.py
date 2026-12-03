"""Company documents: policies, procedures, price rules an administrator uploaded (optional feature `assistant.knowledge`)."""
from .. import knowledge
from .engine import P, Tool


def _search(gateway, args, ctx):
    hits = knowledge.search(args['query'])
    return {'results': hits, 'note': '' if hits else 'No matching documents.'}


def _available(user, ctx, module_states):
    return ctx.has_knowledge


TOOLS = (
    Tool('search_knowledge',
         "Search this company's own documents (policies, procedures, price rules) for 'how do we ...' questions; name the "
         'document you used. Use the ERP tools for live numbers and records, not this.',
         '', (P('query', 'What to look for, in the words of the question', required=True),),
         run=_search, available=_available),
)
