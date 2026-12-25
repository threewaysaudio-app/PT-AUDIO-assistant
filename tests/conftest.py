from __future__ import annotations

from pathlib import Path

import pytest

from pt_audio_assistant.dsp.wav_io import generate_demo_multitrack_pack
from pt_audio_assistant.ptsl.factory import ptsl_manager


@pytest.fixture(scope="session")
def demo_pack(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, str]]:
    folder = tmp_path_factory.mktemp("demo_multitracks")
    files = generate_demo_multitrack_pack(folder)
    return folder, files


@pytest.fixture()
def mock_ptsl():
    ptsl_manager.configure("mock", "127.0.0.1", 31416)
    return ptsl_manager.get_adapter()
