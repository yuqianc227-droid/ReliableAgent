"""Pinned request routing and conservative price profiles for Milestone 1."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    model: str
    base_url: str
    key_env: str
    pricing: dict

    @property
    def model_id(self):
        return self.model.split("/", 1)[1]

    def manifest(self):
        fields = {"model": self.model, "pricing": self.pricing}
        # Preserve the immutable configuration of existing official DeepSeek run directories.
        if self.name != "deepseek":
            fields.update(provider=self.name, base_url=self.base_url, api_key_env=self.key_env)
        return fields


OFFICIAL_PRICING = {"source": "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/",
                    "checked_date": "2026-12-19", "input_rmb_per_million": 2,
                    "output_rmb_per_million": 8, "max_context_tokens": 1_048_576}

PROVIDERS = {
    "deepseek": Provider("deepseek", "deepseek/deepseek-flash", "https://api.deepseek.com",
                         "DEEPSEEK_API_KEY", OFFICIAL_PRICING),
    "gpuhome": Provider("gpuhome", "openai/deepseek-v4.1-flash-1214",
                        "https://tokens.gpuhome.cc/v1", "GPUHOME_API_KEY",
                        {**OFFICIAL_PRICING,
                         "source": "https://tokens.gpuhome.cc/pricing",
                         "input_rmb_per_million": "0.33",
                         "output_rmb_per_million": "1.32",
                         "budget_rate_basis": "Displayed 0.33x fixed-group rates for tencent-deepseek-v4.1-flash-1214; estimate only"}),
}


def provider_from_config(config):
    provider = PROVIDERS[config.get("provider", "deepseek")]
    if any(config.get(key, value if provider.name == "deepseek" else None) != value
           for key, value in provider.manifest().items()):
        raise ValueError("Archived provider configuration differs from the pinned profile")
    return provider
