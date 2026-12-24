from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import export_ai_usage


def test_all_configured_provider_assignments_are_sanitized():
    text = " ".join(f"{name}={name.lower()}-synthetic-private-value" for name in (
        "NVIDIA_API", "GROQ_API", "GEMINI_API", "OPENROUTER_API",
        "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "AI_GATEWAY_API_KEY"))
    sanitized, counts = export_ai_usage.sanitize(text)
    assert "synthetic-private-value" not in sanitized
    assert sanitized.count("[REDACTED]") == 7
    assert counts["sensitive_assignment"] == 7
