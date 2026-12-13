from ai_runtime.config import RuntimeConfig
from ai_runtime.main import parse_args


def test_default_asr_models_are_model_names():
    args = parse_args([])
    assert args.remote_asr == RuntimeConfig().remote_asr_model
    assert args.local_asr == RuntimeConfig().local_asr_model
