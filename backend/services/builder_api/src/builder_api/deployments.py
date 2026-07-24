from __future__ import annotations

import asyncio
import hashlib
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.db.models import Artifact, Deployment
from agent_sdk.settings import Settings


class DeploymentError(RuntimeError):
    """A deployment engine failure that can be safely surfaced to operators."""


@dataclass(frozen=True)
class DeploymentResult:
    image_ref: str
    image_digest: str
    container_name: str
    health_detail: dict[str, object]
    endpoint: str


class DockerDeploymentEngine:
    """Builds a release-pinned runtime image and starts one isolated API container."""

    def __init__(self, settings: Settings, artifact_store: ArtifactObjectStore) -> None:
        self.settings = settings
        self.artifact_store = artifact_store

    async def deploy(self, deployment: Deployment, artifact: Artifact) -> DeploymentResult:
        if not self.settings.deployment_enabled:
            raise DeploymentError("deployment engine is disabled")
        if not self.settings.deployment_runtime_env_file:
            raise DeploymentError("DEPLOYMENT_RUNTIME_ENV_FILE is required for a Docker deployment")
        archive = await asyncio.to_thread(self.artifact_store.download, artifact.object_key)
        digest = hashlib.sha256(archive).hexdigest()
        if digest != deployment.release_artifact_sha256:
            raise DeploymentError("release archive SHA-256 does not match the published release")
        image_ref = self._image_ref(deployment, digest)
        container_name = f"agent-{deployment.name}-{str(deployment.id)[:8]}"
        with tempfile.TemporaryDirectory(prefix="agent-release-") as directory:
            context = Path(directory)
            (context / "release.zip").write_bytes(archive)
            (context / "Dockerfile").write_text(
                "\n".join(
                    (
                        f"FROM {self.settings.deployment_base_image}",
                        "COPY release.zip /opt/agent/release.zip",
                        "RUN python -m runtime_api.deployed verify /opt/agent/release.zip",
                        "ENV AGENT_RELEASE_ARCHIVE=/opt/agent/release.zip",
                        "EXPOSE 8080",
                        "HEALTHCHECK --interval=5s --timeout=2s --retries=12 CMD python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=1).read()\"",
                        "CMD [\"uvicorn\", \"runtime_api.deployed:app\", \"--host\", \"0.0.0.0\", \"--port\", \"8080\"]",
                    )
                ),
                encoding="utf-8",
            )
            await self._run("build", "--tag", image_ref, str(context))
        image_digest = (await self._run("image", "inspect", "--format={{index .RepoDigests 0}}", image_ref)).strip()
        if not image_digest:
            image_digest = (await self._run("image", "inspect", "--format={{.Id}}", image_ref)).strip()
        args = [
            "run",
            "--detach",
            "--name",
            container_name,
            "--env-file",
            self.settings.deployment_runtime_env_file,
            "--env",
            f"DEPLOYMENT_ID={deployment.id}",
            "--env",
            f"DEPLOYMENT_WORKSPACE_ID={deployment.workspace_id}",
            "--env",
            f"DEPLOYMENT_SOLUTION_ID={deployment.solution_id}",
            "--env",
            f"DEPLOYMENT_SOLUTION_VERSION={deployment.solution_version}",
            "--env",
            f"DEPLOYMENT_MAX_CONCURRENCY={deployment.max_concurrency}",
            "--publish",
            f"{self.settings.deployment_publish_host}::8080",
            image_ref,
        ]
        if self.settings.deployment_docker_network:
            args[2:2] = ["--network", self.settings.deployment_docker_network]
        try:
            await self._run(*args)
            health_detail = await self._wait_for_health(container_name)
            endpoint = await self._endpoint_for(container_name)
        except BaseException:
            await self._run("rm", "--force", container_name, check=False)
            raise
        return DeploymentResult(image_ref, image_digest, container_name, health_detail, endpoint)

    async def stop(self, container_name: str) -> None:
        await self._run("rm", "--force", container_name)

    def _image_ref(self, deployment: Deployment, digest: str) -> str:
        safe_name = re.sub(r"[^a-z0-9-]", "-", deployment.name.lower()).strip("-")
        return f"{self.settings.deployment_image_repository}/{safe_name}:{deployment.solution_version}-{digest[:12]}"

    async def _wait_for_health(self, container_name: str) -> dict[str, object]:
        for _ in range(30):
            state = json.loads(await self._run("inspect", "--format={{json .State}}", container_name))
            if not state.get("Running"):
                raise DeploymentError(f"container stopped during startup: {state.get('Error') or state.get('ExitCode')}")
            health = state.get("Health")
            if health is None or health.get("Status") == "healthy":
                return {"container_status": state.get("Status"), "health": health or "not-configured"}
            if health.get("Status") == "unhealthy":
                raise DeploymentError("container health check failed")
            await asyncio.sleep(1)
        raise DeploymentError("container did not become healthy before timeout")

    async def _endpoint_for(self, container_name: str) -> str:
        binding = (await self._run("port", container_name, "8080/tcp")).strip().splitlines()
        if not binding:
            raise DeploymentError("Docker did not publish the deployed Agent port")
        host, separator, port = binding[0].rpartition(":")
        if not separator or not port.isdigit():
            raise DeploymentError("Docker returned an invalid published Agent port")
        parsed = urlsplit(self.settings.deployment_endpoint_base_url)
        hostname = parsed.hostname or host
        netloc = f"{hostname}:{port}"
        return urlunsplit((parsed.scheme or "http", netloc, parsed.path.rstrip("/"), "", ""))

    async def _run(self, *args: str, check: bool = True) -> str:
        try:
            process = await asyncio.create_subprocess_exec(
                self.settings.deployment_docker_binary,
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise DeploymentError(f"cannot invoke Docker: {exc}") from exc
        stdout, stderr = await asyncio.wait_for(
            process.communicate(), timeout=self.settings.deployment_build_timeout_seconds
        )
        output = stdout.decode("utf-8", errors="replace")
        if check and process.returncode:
            detail = stderr.decode("utf-8", errors="replace").strip()
            raise DeploymentError(detail or f"Docker command failed: {' '.join(args[:2])}")
        return output
