import os
import tempfile

os.environ["CROSSLAB_AGENT_HOME"] = tempfile.mkdtemp(prefix="crosslab-agent-test-")
