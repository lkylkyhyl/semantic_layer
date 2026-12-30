"""Read-only WitnessGraph contract tools over MCP stdio."""

PROTOCOL_VERSION = "2025-11-25"


class RPCError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code = code
        self.data = data
