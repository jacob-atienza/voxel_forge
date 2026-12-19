import os

import pytest
from PIL import Image

from voxel_forge.agent.codex_provider import CodexProvider


@pytest.mark.provider
@pytest.mark.skipif(
    os.environ.get("VOXEL_FORGE_TEST_CODEX") != "1",
    reason="live Codex inference requires explicit opt-in",
)
def test_real_codex_structured_vision(tmp_path):
    image = tmp_path / "red.png"
    Image.new("RGB", (48, 48), (240, 20, 20)).save(image)
    provider = CodexProvider(timeout=120)
    provider.verify()
    result, usage = provider.tool(
        "vision_probe",
        {
            "type": "object",
            "properties": {"color": {"type": "string"}},
            "required": ["color"],
            "additionalProperties": False,
        },
        "Look at the attached image. Return its dominant color as one English color word.",
        {},
        [image],
        256,
    )
    assert result["color"].lower() == "red" and usage["total_tokens"] > 0
