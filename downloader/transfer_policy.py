"""Shared HTTP engine selection and request options, independent of queue management."""

from dataclasses import dataclass
from typing import Any


@dataclass
class HttpTransferPolicy:
    request_kwargs: dict[str, Any]
    method: str
    post_data: Any
    chunk_size: int
    split: int
    use_aria2: bool

    @classmethod
    def from_job(cls, job, resolved, settings):
        def option(key, default=None):
            return resolved[key] if key in resolved else job.options.get(key, default)

        method = (option("method", "GET") or "GET").upper()
        post_data = option("post_data")
        # Resolvers may prohibit range requests or limit connections for a host.
        split = max(1, min(16, int(settings.get("aria2_http_split", 8))))
        limit = option("max_connections")
        if limit is not None:
            split = min(split, max(1, int(limit)))
        resolved_referer = resolved.get("referer")
        if not resolved_referer and isinstance(resolved.get("headers"), dict):
            for hk, hv in resolved["headers"].items():
                if str(hk).lower() == "referer" and hv:
                    resolved_referer = str(hv)
                    break
        effective_referer = (
            resolved_referer if resolved_referer else job.options.get("referer")
        )
        effective_proxy = str(option("proxy") or "").strip()
        if not effective_proxy:
            svc_name = str(
                resolved.get("source_service") or getattr(job, "service_name", "") or ""
            ).strip().lower()
            target_url_lower = str(job.resolved_url or "").lower()
            if svc_name == "gofile" or "gofile.io" in target_url_lower:
                effective_proxy = str(settings.get("gofile_proxy") or "").strip()
        if not effective_proxy:
            from config import get_active_always_proxy, get_fallback_proxy

            if job.options.get("_use_fallback_proxy"):
                effective_proxy = get_fallback_proxy(settings) or get_active_always_proxy(
                    settings
                )
            else:
                effective_proxy = get_active_always_proxy(settings)

        request = dict(
            url=job.resolved_url,
            dest_dir=job.download_dir,
            filename=job.filename,
            partial_id=job.id,
            headers=option("headers"),
            cookies=option("cookies"),
            referer=effective_referer,
            allow_html=bool(
                option("allow_html", False)
                or settings.get("allow_html_downloads", False)
            ),
            proxy=effective_proxy or None,
        )
        # aria2c는 SOCKS 프록시를 직접 지원하지 않으므로 SOCKS 프록시 사용 시 requests 엔진 사용
        is_socks_proxy = effective_proxy.lower().startswith(("socks5://", "socks5h://", "socks4://"))
        use_aria2 = bool(
            settings.get("aria2_http_enabled", False)
            and method == "GET"
            and not post_data
            and option("allow_parallel", True)
            and not is_socks_proxy
            and (job.resolved_url or "").lower().startswith(("http://", "https://"))
        )
        return cls(
            request,
            method,
            post_data,
            settings.get("chunk_size_kb", 256) * 1024,
            split,
            use_aria2,
        )

    @property
    def standard_kwargs(self) -> dict[str, Any]:
        return dict(
            self.request_kwargs,
            method=self.method,
            post_data=self.post_data,
            chunk_size=self.chunk_size,
        )
