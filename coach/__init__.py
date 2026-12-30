"""The study coach. Importing it switches LangSmith tracing off."""

import os

# Tracing uploads everything the graph sees, so a student who uses LangSmith in another project
# would upload their notes. This file runs before any other coach file imports LangChain, and
# LangSmith looks at this variable before all its other names for the same setting.
os.environ["LANGSMITH_TRACING_V2"] = "false"

# Old names for the same setting. LangChain stops with an error if one of them is set while
# tracing is off.
os.environ.pop("LANGCHAIN_TRACING", None)
os.environ.pop("LANGCHAIN_HANDLER", None)
