"""
Backward compatibility proxy for utilities.log_utils
Alias this module directly to utilities.log_utils in sys.modules.
"""
import sys
import utilities.log_utils as _log_utils

sys.modules[__name__] = _log_utils
