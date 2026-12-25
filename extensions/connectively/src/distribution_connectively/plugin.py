from campaign_mcp.plugins import Plugin

PLUGIN = Plugin(
    name="connectively",
    instructions=(
        "For opt-in HARO discovery, the local campaign-mcp haro <website> inbox supports "
        "Connectively's free open questions via the user's own browser authorization. "
        "Use the original email as a fallback. Keep questions private and submit only after individual review in the inbox."
    ),
)
