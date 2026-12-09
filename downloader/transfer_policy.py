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
        request = dict(
            url=job.resolved_url,
            dest_dir=job.download_dir,
            filename=job.filename,
            partial_id=job.id,
            headers=option("headers"),
            cookies=option("cookies"),
            referer=effective_referer,
            allow_html=bool(option("allow_html", False)),
        )
        use_aria2 = bool(
            settings.get("aria2_http_enabled", False)
            and method == "GET"
            and not post_data
            and option("allow_parallel", True)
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
