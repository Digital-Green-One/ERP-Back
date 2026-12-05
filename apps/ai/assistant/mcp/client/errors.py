class McpError(ValueError):
    """The connector could not do what was asked. The message is ours and safe to show (to the administrator or the model):
    what a server says in an error is untrusted text and is never put in one."""
