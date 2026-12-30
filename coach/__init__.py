"""The study coach. Importing it switches LangSmith tracing off and removes network settings."""

import os

# Tracing uploads everything the graph sees, so a student who uses LangSmith in another project
# would upload their notes. This file runs before any other coach file imports LangChain, and
# LangSmith looks at this variable before all its other names for the same setting.
os.environ["LANGSMITH_TRACING_V2"] = "false"

# Old names for the same setting. LangChain stops with an error if one of them is set while
# tracing is off.
os.environ.pop("LANGCHAIN_TRACING", None)
os.environ.pop("LANGCHAIN_HANDLER", None)

# Proxies, certificates and Ollama's address. "import ollama" reads these settings, and a wrong
# value stops it with an error. The coach only talks to this computer and needs none of them.
# They are removed from this process only, so the student's other programs still have them.
for setting in [
    "OLLAMA_HOST",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
]:
    os.environ.pop(setting, None)
