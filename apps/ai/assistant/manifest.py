from apps.core.system.registry import Entity, Feature, Module, register

register(
    Module('assistant', 'AI assistant', domain='ai',
           description='Ask questions about the company\'s data in plain language (stock, sales, dues, cash, people, '
                       'books). It sees only what the signed-in user may see.'),
    Feature('assistant.allow_changes', 'Assistant may propose changes',
            description='The assistant can prepare a purchase order or an expense for the user to approve. '
                        'Off = it only answers questions.'),

    Feature('assistant.mcp', 'MCP access', default=False,
            description='Lets an MCP client (Claude Desktop, Claude Code …) read ERP data with the signed-in user\'s own '
                        'access token, read-only. Off by default.'),
    Feature('assistant.mcp_client', 'External tools (MCP servers)', default=False,
            description='Lets the assistant use the tools of other MCP servers that an administrator connects and approves '
                        'tool by tool. Their tools run outside the ERP\'s permissions, so each one is switched on '
                        'separately and, unless marked as read-only, waits for the user\'s approval. Off by default.'),
    Feature('assistant.knowledge', 'Company documents', default=False,
            description='The assistant can search the documents an administrator uploads (policies, procedures, price '
                        'rules) when answering "how do we …" questions. Off by default.'),
    Feature('assistant.limits', 'Assistant usage limits',
            config={'per_minute': 10, 'per_day': 300},
            description='How many questions one person may ask the assistant per minute and per day (0 = no limit). '
                        'Protects the AI bill and the server from a runaway script or a stuck button.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('assistant.chat', 'AI assistant'),
    Entity('assistant.usage', 'Assistant usage report'),
    Entity('assistant.knowledge', 'Assistant documents'),
    Entity('assistant.connectors', 'Assistant connections to other MCP servers'),
)
