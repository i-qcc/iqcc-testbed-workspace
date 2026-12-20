from iqcc_cloud_client import IQCC_Cloud

from qm import program
from qm.qua import *
from qualibrate_config.resolvers import get_qualibrate_config, get_qualibrate_config_path


# The backend is the active qualibrate project, so no backend name is written here.
# Switch with `uv run python user_scripts/switch_backend.py <backend>`.
qc = IQCC_Cloud(get_qualibrate_config(get_qualibrate_config_path()).project)

run_data = qc.execute(
    terminal_output=True,
    options={
        "timeout": 30,
        "pre_hook": "./instruments_hook.py",
 #       "post_hook": "./instruments_hook.py",
    },
)