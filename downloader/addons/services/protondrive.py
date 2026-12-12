"""protondrive hosting addon metadata and task integration."""

from typing import Any, Callable, Dict, Optional

from ...resolvers.base import BaseResolver
from ..base import HostingAddon


class ProtonDriveAddon(HostingAddon):
    addon_id = "protondrive"
    name = "Proton Drive"
    category = "cloud"
    domains = ["drive.proton.me", "drive.protonmail.com"]
    badge_class = "badge-protondrive"
    badge_label = "Proton Drive"
    badge_style = {
        "background": "rgba(109, 74, 255, 0.16)",
        "color": "#a78bfa",
        "border": "1px solid rgba(109, 74, 255, 0.35)",
    }
    description = "Proton Drive 공개 공유 링크 E2EE 브라우저 복호화 다운로드 지원"
    priority = 105

    def create_resolver(self) -> BaseResolver:
        from ...resolvers.protondrive import ProtonDriveResolver

        return ProtonDriveResolver()

    def can_restore_task(self, job: Any) -> bool:
        from ...resolvers.protondrive import is_proton_drive_url

        opts = getattr(job, "options", {}) or {}
        target = (
            opts.get("proton_url")
            or getattr(job, "resolved_url", "")
            or getattr(job, "original_url", "")
        )
        return bool(opts.get("proton_token") and is_proton_drive_url(str(target)))

    def restore_task(
        self,
        job: Any,
        progress_callback: Optional[Callable] = None,
        settings: Optional[Dict[str, Any]] = None,
    ) -> Any:
        from ...resolvers.protondrive import ProtonDriveDownloadTask
        from ...url_helper import get_candidate_passwords

        opts = getattr(job, "options", {}) or {}
        target_url = str(
            opts.get("proton_url")
            or getattr(job, "resolved_url", "")
            or getattr(job, "original_url", "")
        )
        pwd_candidates = get_candidate_passwords(target_url, opts)
        proxy = str(opts.get("proxy") or "").strip()
        if not proxy and settings:
            try:
                import config

                proxy = config.get_active_always_proxy(settings)
            except Exception:
                pass
        return ProtonDriveDownloadTask(
            url=target_url,
            dest_dir=getattr(job, "download_dir", ""),
            filename=getattr(job, "filename", ""),
            password_candidates=pwd_candidates,
            proxy=proxy,
            progress_callback=progress_callback,
            job_ref=job,
            partial_id=getattr(job, "id", ""),
        )
