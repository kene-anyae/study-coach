"""The study coach. Importing it switches LangSmith tracing and network settings off."""

import os

# Tracing uploads everything the graph sees, so a student who uses LangSmith in another project
# would upload their notes. This file runs before any other coach file imports LangChain, and
# LangSmith looks at this variable before all its other names for the same setting.
os.environ["LANGSMITH_TRACING_V2"] = "false"

# Old names for the same setting. LangChain stops with an error if one of them is set while
# tracing is off.
os.environ.pop("LANGCHAIN_TRACING", None)
os.environ.pop("LANGCHAIN_HANDLER", None)

# "import ollama" reads settings for proxies, certificates, and Ollama's address and key. A wrong
# value stops it with an error, and the key would be sent to any program on Ollama's port. The
# coach only talks to this computer and needs none of them. We change them for this process only,
# so the student's other programs still have them.

# "*" means "no proxy for any address". It also switches off a proxy from the Windows settings,
# which we could not remove here.
os.environ["NO_PROXY"] = "*"

for setting in ["OLLAMA_HOST", "OLLAMA_API_KEY", "SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR"]:
    os.environ.pop(setting, None)
