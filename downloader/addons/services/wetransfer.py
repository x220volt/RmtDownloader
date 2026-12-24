"""WeTransfer hosting addon metadata and resolver registration."""

from ...resolvers.base import BaseResolver
from ..base import HostingAddon


class WeTransferAddon(HostingAddon):
    addon_id = "wetransfer"
    name = "WeTransfer"
    category = "cloud"
    domains = ["we.tl", "wetransfer.com"]
    badge_class = "badge-wetransfer"
    badge_label = "WeTransfer (we.tl)"
    badge_style = {
        "background": "rgba(59, 130, 246, 0.16)",
        "color": "#60a5fa",
        "border": "1px solid rgba(59, 130, 246, 0.35)",
    }
    description = "WeTransfer 단축/공유 링크 v4 API 직링크 자동 추출 및 비밀번호 지원"
    priority = 125

    def create_resolver(self) -> BaseResolver:
        from ...resolvers.wetransfer import WeTransferResolver

        return WeTransferResolver()
