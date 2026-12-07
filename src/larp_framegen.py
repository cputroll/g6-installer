"""Read-only NVIDIA RTX family capability detection and SM86 frame-generation policy.

Classifies NVIDIA consumer RTX families (20/30/40/50) and architectures from the
existing read-only Windows DXGI adapter inventory in ``larp_nvidia`` without
spawning subprocesses, writing driver profiles, accessing the network, or
launching games.

Policy summary:
- Whole RTX 30-series (SM 8.6 architecture): returns ``FrameGenStatus.SM86_AUTO_DLSS_FG``
  meaning auto-enable DLSS Frame Generation through LARP's NGX path using the
  pinned ``sdli1995/dlssg_for_sm86`` v0.4.3 release constants, with unverified
  prerequisites exposed as structured data.
- RTX 20-series (SM 7.5): DLSS Super Resolution remains available; native DLSS
  Frame Generation is unavailable; AMD FSR 3.1 2x is opt-in only if listed in F10.
- RTX 40-series (SM 8.9): native DLSS Frame Generation (or AMD FSR
  3.1 2x) is opt-in only if listed in F10; default remains off.
- RTX 50-series (SM 12.0): native DLSS Frame Generation is enabled by default,
  without an SM86 release or prerequisites.
- Unknown, workstation, non-RTX, non-NVIDIA, or mixed/ambiguous NVIDIA hardware
  fail closed to ``FrameGenStatus.OFF_UNKNOWN``.
- Exposes the VRAM-based shader-heap tier directly from ``larp_nvidia.choose_target_mb``.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import hmac
import logging
import os
import re

import larp_nvidia

logger = logging.getLogger(__name__)

DEFAULT_FRAME_GENERATION = 'off'
SM86_ARCHITECTURE = 'sm_86'

_SHA256_RE = re.compile(r'^[0-9a-fA-F]{64}$')
_NON_NVIDIA_VENDOR_RE = re.compile(
    r'\b(?:amd|radeon|intel|arc|uhd|iris|microsoft|basic\s+render|'
    r'vmware|virtualbox|parsec|citrix|remote\s+desktop)\b',
    re.IGNORECASE,
)
_WORKSTATION_QUALIFIER_RE = re.compile(
    r'\b(?:quadro|tesla|titan|ada|blackwell|pro|workstation|grid|vgpu|cmp)\b',
    re.IGNORECASE,
)
_RTX_TOKEN_RE = re.compile(r'(?<![A-Za-z0-9])RTX(?![A-Za-z0-9])', re.IGNORECASE)
# Generation-family pattern (not a SKU allowlist): matches consumer GeForce RTX
# 20xx/30xx/40xx/50xx while excluding workstation x000 names (e.g. RTX 3000/4000/5000).
_CONSUMER_RTX_RE = re.compile(
    r'(?<![A-Za-z0-9])RTX[\s-]+(20[5-8]0|[345]0[5-9]0)(?:(?![A-Za-z0-9])|(?=(?:Ti|D)\b))',
    re.IGNORECASE,
)
_NON_RTX_NVIDIA_RE = re.compile(
    r'(?<![A-Za-z0-9])(?:GTX|GT|MX)[\s-]?\d{3,4}(?![0-9])',
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ReleaseAsset:
    """Pinned upstream GitHub release asset metadata (API-verified digest)."""
    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Sm86ReleaseSpec:
    """Pinned ``sdli1995/dlssg_for_sm86`` release specification and archive layout."""
    repo: str
    tag: str
    release_url: str
    archive: ReleaseAsset
    checksum_file: ReleaseAsset
    core_members: tuple[str, ...]
    optional_members: tuple[str, ...]
    alternative_proxies: tuple[str, ...]


@dataclass(frozen=True)
class PrerequisiteItem:
    """Target prerequisite metadata exposed to the integration lane (never pre-verified)."""
    key: str
    requirement: str
    verified: bool = False


@dataclass(frozen=True)
class ShaderHeapTier:
    """VRAM-derived shader-heap tier delegated to ``larp_nvidia.choose_target_mb``."""
    vram_mib: int | None
    target_mb: int | None
    recommended_args: str | None


# Pinned official sdli1995/dlssg_for_sm86 v0.4.3 release assets (GitHub API verified).
SM86_REPO = 'sdli1995/dlssg_for_sm86'
SM86_RELEASE_TAG = '0.4.3'
SM86_RELEASE_URL = 'https://github.com/sdli1995/dlssg_for_sm86/releases/tag/0.4.3'

SM86_ZIP_NAME = 'dlssg-release-0.4.3-x64.zip'
SM86_ZIP_URL = (
    'https://github.com/sdli1995/dlssg_for_sm86/releases/download/0.4.3/'
    'dlssg-release-0.4.3-x64.zip'
)
SM86_ZIP_SIZE = 145_625_189
SM86_ZIP_SHA256 = 'abc7ea3813d95558d6d46f5618145d35e413d897f61409e507e5ea951c009560'

SM86_SHA256_NAME = 'dlssg-release-0.4.3-x64.zip.sha256'
SM86_SHA256_URL = (
    'https://github.com/sdli1995/dlssg_for_sm86/releases/download/0.4.3/'
    'dlssg-release-0.4.3-x64.zip.sha256'
)
SM86_SHA256_SIZE = 95
SM86_SHA256_DIGEST = 'b35c33ac8878041e2ac03aabe06924c5c66565afe001a2f8bec2d637d1eadf9e'

SM86_PROXY_MEMBER = 'version.dll'
SM86_CONFIG_MEMBER = 'dlssg_sm86.ini'
SM86_CORE_MEMBERS: tuple[str, ...] = (
    SM86_PROXY_MEMBER,
    SM86_CONFIG_MEMBER,
    'dlssg_sm86/backend/sm86_backend.dll',
    'dlssg_sm86/kernels/fg_kernels.dll',
    'dlssg_sm86/runtime/nvngx_dlssg.dll',
)
SM86_OPTIONAL_MEMBERS: tuple[str, ...] = (
    'dlssg_sm86/xefg/xefg_kernels.dll',
    'dlssg_sm86/sr/nvngx_dlss.dll',
    'dlssg_sm86/sr/sr_kernels.dll',
    'dlssg_sm86/rr/nvngx_dlssd.dll',
    'dlssg_sm86/rr/rr_kernels.dll',
    'manifest.json',
)
SM86_ALTERNATIVE_PROXY_MEMBERS: tuple[str, ...] = (
    'alternatives/winmm.dll',
    'alternatives/dbghelp.dll',
    'alternatives/dinput8.dll',
    'alternatives/dxgi.dll',
    'alternatives/d3d12.dll',
)

SM86_RELEASE = Sm86ReleaseSpec(
    repo=SM86_REPO,
    tag=SM86_RELEASE_TAG,
    release_url=SM86_RELEASE_URL,
    archive=ReleaseAsset(
        name=SM86_ZIP_NAME,
        url=SM86_ZIP_URL,
        size=SM86_ZIP_SIZE,
        sha256=SM86_ZIP_SHA256,
    ),
    checksum_file=ReleaseAsset(
        name=SM86_SHA256_NAME,
        url=SM86_SHA256_URL,
        size=SM86_SHA256_SIZE,
        sha256=SM86_SHA256_DIGEST,
    ),
    core_members=SM86_CORE_MEMBERS,
    optional_members=SM86_OPTIONAL_MEMBERS,
    alternative_proxies=SM86_ALTERNATIVE_PROXY_MEMBERS,
)

# API-verified sibling reference for the 0.4.3-bugfix release (published 2026-12-06).
SM86_RELEASE_0_4_3_BUGFIX = Sm86ReleaseSpec(
    repo=SM86_REPO,
    tag='0.4.3-bugfix',
    release_url='https://github.com/sdli1995/dlssg_for_sm86/releases/tag/0.4.3-bugfix',
    archive=ReleaseAsset(
        name='dlssg-release-0.4.3-bugfix-x64.zip',
        url=(
            'https://github.com/sdli1995/dlssg_for_sm86/releases/download/0.4.3-bugfix/'
            'dlssg-release-0.4.3-bugfix-x64.zip'
        ),
        size=145_648_549,
        sha256='e36771be0c5e49b63cd54532d6adcc99b285c1f8ab30cdcc8c2265f7e357aa44',
    ),
    checksum_file=ReleaseAsset(
        name='dlssg-release-0.4.3-bugfix-x64.zip.sha256',
        url=(
            'https://github.com/sdli1995/dlssg_for_sm86/releases/download/0.4.3-bugfix/'
            'dlssg-release-0.4.3-bugfix-x64.zip.sha256'
        ),
        size=102,
        sha256='5aad7cc08a48da9254e4fd177ac690b1d9d11581a00879920a3a8a4ac193c8a1',
    ),
    core_members=SM86_CORE_MEMBERS,
    optional_members=SM86_OPTIONAL_MEMBERS,
    alternative_proxies=SM86_ALTERNATIVE_PROXY_MEMBERS,
)

# Recorded prerequisites for SM 8.6 workaround (always verified=False; never assumed checked).
SM86_PREREQUISITES: tuple[PrerequisiteItem, ...] = (
    PrerequisiteItem(key='os', requirement='Windows 10/11 x64', verified=False),
    PrerequisiteItem(key='graphics_api', requirement='Direct3D 12 (D3D12)', verified=False),
    PrerequisiteItem(
        key='hags',
        requirement='Hardware-Accelerated GPU Scheduling (HAGS) enabled in Windows',
        verified=False,
    ),
    PrerequisiteItem(
        key='driver',
        requirement='NVIDIA driver R580+ (CUDA 13+)',
        verified=False,
    ),
    PrerequisiteItem(
        key='usage_scope',
        requirement='Offline / single-player only',
        verified=False,
    ),
    PrerequisiteItem(
        key='anti_cheat_risk',
        requirement='Anti-cheat risk: unofficial proxy DLLs may be blocked or flagged in online titles',
        verified=False,
    ),
)

_HINT_SM86_AUTO = (
    'RTX 30-series (SM 8.6) detected: DLSS Frame Generation will auto-enable through '
    "LARP's NGX path using the pinned SM86 v0.4.3 workaround. Prerequisites (not "
    'verified here): Windows 10/11 x64, D3D12, HAGS on, NVIDIA R580+/CUDA 13 driver; '
    'offline/single-player only (anti-cheat risk).'
)
_HINT_RTX_20_FSR = (
    'Frame Generation stays off by default. Native DLSS Frame Generation is unavailable '
    'on RTX 20-series GPUs (DLSS Super Resolution remains available); if listed in the '
    'F10 menu, AMD FSR 3.1 2x Frame Generation is an optional setting.'
)
_HINT_RTX_40 = (
    'Frame Generation stays off by default. On RTX 40 GPUs, native DLSS Frame '
    'Generation (or AMD FSR 3.1 2x) can be enabled optionally if listed in the F10 menu.'
)
_HINT_RTX_50 = 'RTX 50-series detected: native DLSS Frame Generation is enabled by default.'
_HINT_FAIL_CLOSED = (
    'Frame Generation stays off by default; leave it off unless listed in the F10 menu.'
)


class RtxFamily(StrEnum):
    """Official NVIDIA consumer RTX family classification (fail-closed)."""
    RTX_20 = 'rtx_20'
    RTX_30 = 'rtx_30'
    RTX_40 = 'rtx_40'
    RTX_50 = 'rtx_50'
    UNSUPPORTED = 'unsupported'
    AMBIGUOUS = 'ambiguous'
    UNKNOWN = 'unknown'


FAMILY_ARCHITECTURES: dict[RtxFamily, str] = {
    RtxFamily.RTX_20: 'sm_75',
    RtxFamily.RTX_30: SM86_ARCHITECTURE,
    RtxFamily.RTX_40: 'sm_89',
    RtxFamily.RTX_50: 'sm_120',
}


class FrameGenStatus(StrEnum):
    """Structured frame-generation policy outcome for the integration lane."""
    SM86_AUTO_DLSS_FG = 'sm86_auto_dlss_fg'
    NATIVE_AUTO_DLSS_FG = 'native_auto_dlss_fg'
    NATIVE_DLSS_FG_OPT_IN = 'native_dlss_fg_opt_in'
    FSR_F10_OPT_IN = 'fsr_f10_opt_in'
    OFF_UNKNOWN = 'off_unknown'


@dataclass(frozen=True)
class FrameGenCapability:
    """Read-only GPU family, architecture, and shader-heap tier capability summary."""
    family: RtxFamily
    architecture: str | None
    dlss_sr_supported: bool
    native_dlss_fg_eligible: bool
    sm86_workaround_eligible: bool
    shader_heap_tier: ShaderHeapTier
    gpu_names: tuple[str, ...] = ()
    source: str | None = None
    detail: str | None = None


class FrameGenHint(str):
    """Backwards-compatible ``str`` carrying structured frame-generation policy data."""

    status: FrameGenStatus
    family: RtxFamily
    architecture: str | None
    auto_enable_dlss_fg: bool
    ngx_path_enabled: bool
    dlss_sr_supported: bool
    native_dlss_fg_eligible: bool
    sm86_release: Sm86ReleaseSpec | None
    prerequisites: tuple[PrerequisiteItem, ...]
    prerequisites_verified: bool
    shader_heap_tier: ShaderHeapTier
    vram_mib: int | None
    shader_heap_mb: int | None
    shader_heap_args: str | None
    gpu_names: tuple[str, ...]
    source: str | None
    detail: str | None

    def __new__(
        cls,
        message: str,
        *,
        status: FrameGenStatus,
        family: RtxFamily,
        architecture: str | None = None,
        auto_enable_dlss_fg: bool = False,
        ngx_path_enabled: bool = False,
        dlss_sr_supported: bool = False,
        native_dlss_fg_eligible: bool = False,
        sm86_release: Sm86ReleaseSpec | None = None,
        prerequisites: tuple[PrerequisiteItem, ...] = (),
        prerequisites_verified: bool = False,
        shader_heap_tier: ShaderHeapTier | None = None,
        gpu_names: tuple[str, ...] = (),
        source: str | None = None,
        detail: str | None = None,
    ) -> 'FrameGenHint':
        tier = shader_heap_tier or ShaderHeapTier(None, None, None)
        obj = super().__new__(cls, message)
        obj.status = FrameGenStatus(status)
        obj.family = RtxFamily(family)
        obj.architecture = architecture
        obj.auto_enable_dlss_fg = bool(auto_enable_dlss_fg)
        obj.ngx_path_enabled = bool(ngx_path_enabled)
        obj.dlss_sr_supported = bool(dlss_sr_supported)
        obj.native_dlss_fg_eligible = bool(native_dlss_fg_eligible)
        obj.sm86_release = sm86_release
        obj.prerequisites = prerequisites
        obj.prerequisites_verified = bool(prerequisites_verified)
        obj.shader_heap_tier = tier
        obj.vram_mib = tier.vram_mib
        obj.shader_heap_mb = tier.target_mb
        obj.shader_heap_args = tier.recommended_args
        obj.gpu_names = tuple(gpu_names)
        obj.source = source
        obj.detail = detail
        return obj

    @property
    def message(self) -> str:
        return str(self)

    def __repr__(self) -> str:
        return (
            f'FrameGenHint(status={self.status.value!r}, family={self.family.value!r}, '
            f'architecture={self.architecture!r}, auto_enable_dlss_fg={self.auto_enable_dlss_fg!r}, '
            f'shader_heap_mb={self.shader_heap_mb!r}, vram_mib={self.vram_mib!r})'
        )


def verify_sha256_bytes(payload: bytes, expected_sha256: str) -> bool:
    """Constant-time SHA-256 verification helper for pinned release assets."""
    if not isinstance(payload, (bytes, bytearray, memoryview)) or not isinstance(expected_sha256, str):
        return False
    normalized = expected_sha256.strip().lower()
    if not _SHA256_RE.fullmatch(normalized):
        return False
    actual = hashlib.sha256(payload).hexdigest().lower()
    return hmac.compare_digest(actual, normalized)


def classify_gpu_name(name: str | None) -> RtxFamily:
    """Classify a single NVIDIA adapter description into a consumer RTX family.

    Uses generation-family matching (covering the whole RTX 30-series SM 8.6
    family without a model allowlist) and fails closed on workstation, future,
    unrecognized, or conflicting strings.
    """
    if not isinstance(name, str):
        return RtxFamily.UNKNOWN
    cleaned = ' '.join(name.split())
    if not cleaned:
        return RtxFamily.UNKNOWN
    if _NON_NVIDIA_VENDOR_RE.search(cleaned):
        return RtxFamily.UNKNOWN
    if _WORKSTATION_QUALIFIER_RE.search(cleaned):
        return RtxFamily.UNKNOWN

    consumer_models = _CONSUMER_RTX_RE.findall(cleaned)
    rtx_tokens = _RTX_TOKEN_RE.findall(cleaned)
    has_non_rtx = bool(_NON_RTX_NVIDIA_RE.search(cleaned))

    if consumer_models:
        if len(rtx_tokens) != len(consumer_models) or has_non_rtx:
            return RtxFamily.AMBIGUOUS
        unique_models = {model.upper() for model in consumer_models}
        if len(unique_models) > 1:
            return RtxFamily.AMBIGUOUS
        prefix = next(iter(unique_models))[:2]
        if prefix == '20':
            return RtxFamily.RTX_20
        if prefix == '30':
            return RtxFamily.RTX_30
        if prefix == '40':
            return RtxFamily.RTX_40
        if prefix == '50':
            return RtxFamily.RTX_50
        return RtxFamily.UNKNOWN

    if rtx_tokens:
        return RtxFamily.UNKNOWN
    if has_non_rtx:
        return RtxFamily.UNSUPPORTED
    return RtxFamily.UNKNOWN


def shader_heap_tier_for_vram(vram_mib: int | None) -> ShaderHeapTier:
    """Resolve VRAM shader-heap tier via ``larp_nvidia.choose_target_mb``."""
    if (
        vram_mib is None
        or not isinstance(vram_mib, int)
        or isinstance(vram_mib, bool)
        or not (0 < vram_mib <= larp_nvidia.MAX_REASONABLE_VRAM_MIB)
    ):
        return ShaderHeapTier(vram_mib=None, target_mb=None, recommended_args=None)
    target_mb = larp_nvidia.choose_target_mb(vram_mib)
    recommended_args = larp_nvidia.MANUAL_SETUP_ARGS.get(target_mb) if target_mb is not None else None
    return ShaderHeapTier(
        vram_mib=vram_mib,
        target_mb=target_mb,
        recommended_args=recommended_args,
    )


def _capability_for_family(
    family: RtxFamily,
    *,
    vram_mib: int | None = None,
    gpu_names: tuple[str, ...] = (),
    source: str | None = None,
    detail: str | None = None,
) -> FrameGenCapability:
    architecture = FAMILY_ARCHITECTURES.get(family)
    if family in (RtxFamily.RTX_20, RtxFamily.RTX_30, RtxFamily.RTX_40, RtxFamily.RTX_50):
        tier = shader_heap_tier_for_vram(vram_mib)
        return FrameGenCapability(
            family=family,
            architecture=architecture,
            dlss_sr_supported=True,
            native_dlss_fg_eligible=family in (RtxFamily.RTX_40, RtxFamily.RTX_50),
            sm86_workaround_eligible=(architecture == SM86_ARCHITECTURE),
            shader_heap_tier=tier,
            gpu_names=gpu_names,
            source=source,
            detail=detail,
        )
    return FrameGenCapability(
        family=family,
        architecture=None,
        dlss_sr_supported=False,
        native_dlss_fg_eligible=False,
        sm86_workaround_eligible=False,
        shader_heap_tier=ShaderHeapTier(vram_mib=None, target_mb=None, recommended_args=None),
        gpu_names=gpu_names,
        source=source,
        detail=detail,
    )


def capability_from_adapters(
    adapters: Sequence[tuple[str, int, int, int]] | None,
    *,
    source: str = 'dxgi',
) -> FrameGenCapability:
    """Derive RTX family, SM architecture, and shader-heap tier from DXGI adapters.

    Accepts the ``(name, vendor_id, vram_mib, flags)`` tuple layout returned by
    ``larp_nvidia._enumerate_dxgi_adapters()``. Ignores software adapters, allows
    a non-NVIDIA iGPU alongside a single unambiguous NVIDIA RTX family, and fails
    closed on unknown or mixed NVIDIA hardware.
    """
    if adapters is None:
        return _capability_for_family(
            RtxFamily.UNKNOWN,
            source=source,
            detail='adapter inventory unavailable',
        )

    hw_adapters = [
        (str(name).strip(), int(vendor_id), int(vram_mib))
        for name, vendor_id, vram_mib, flags in adapters
        if not (int(flags) & larp_nvidia.DXGI_ADAPTER_FLAG_SOFTWARE)
    ]
    if not hw_adapters:
        return _capability_for_family(
            RtxFamily.UNKNOWN,
            source=source,
            detail='no hardware display adapters reported',
        )

    nvidia_adapters = [
        (name, vram_mib)
        for name, vendor_id, vram_mib in hw_adapters
        if vendor_id == larp_nvidia.NVIDIA_VENDOR_ID
    ]
    if not nvidia_adapters:
        other_names = tuple(name for name, _vendor_id, _vram in hw_adapters if name)
        return _capability_for_family(
            RtxFamily.UNSUPPORTED,
            gpu_names=other_names,
            source=source,
            detail='no NVIDIA hardware adapter detected',
        )

    nvidia_names = tuple(name for name, _vram in nvidia_adapters)
    classified = [classify_gpu_name(name) for name in nvidia_names]
    unique_families = set(classified)

    if len(nvidia_adapters) > 1:
        if (
            len(unique_families) != 1
            or next(iter(unique_families)) not in FAMILY_ARCHITECTURES
        ):
            return _capability_for_family(
                RtxFamily.AMBIGUOUS,
                gpu_names=nvidia_names,
                source=source,
                detail='multiple or mixed NVIDIA adapters detected',
            )

    family = classified[0]
    valid_vrams = [
        vram_mib
        for _name, vram_mib in nvidia_adapters
        if 0 < vram_mib <= larp_nvidia.MAX_REASONABLE_VRAM_MIB
    ]
    selected_vram = max(valid_vrams) if valid_vrams else None

    detail = None
    if family == RtxFamily.AMBIGUOUS:
        detail = 'ambiguous NVIDIA adapter description'
    elif family == RtxFamily.UNKNOWN:
        detail = 'unrecognized NVIDIA adapter family'
    elif family == RtxFamily.UNSUPPORTED:
        detail = 'non-RTX NVIDIA adapter detected'
    return _capability_for_family(
        family,
        vram_mib=selected_vram,
        gpu_names=nvidia_names,
        source=source,
        detail=detail,
    )


def detect_rtx_capability() -> FrameGenCapability:
    """Detect RTX family, architecture, and VRAM tier via ``larp_nvidia`` DXGI inventory."""
    if os.name != 'nt':
        return _capability_for_family(
            RtxFamily.UNKNOWN,
            source='dxgi',
            detail='RTX capability detection requires Windows',
        )
    try:
        adapters = larp_nvidia._enumerate_dxgi_adapters()
    except OSError as exc:
        logger.warning('failing DXGI adapter enumeration for frame-generation guidance: %s', exc)
        return _capability_for_family(
            RtxFamily.UNKNOWN,
            source='dxgi',
            detail=str(exc),
        )
    except Exception as exc:  # noqa: BLE001 - fail closed without raising into launcher UI
        logger.warning('failing RTX capability detection unexpectedly: %s', exc)
        return _capability_for_family(
            RtxFamily.UNKNOWN,
            source='dxgi',
            detail=str(exc),
        )
    return capability_from_adapters(adapters, source='dxgi')


def build_frame_generation_hint(capability: FrameGenCapability) -> FrameGenHint:
    """Build a structured ``FrameGenHint`` (``str`` subclass) from detected capability."""
    if capability.sm86_workaround_eligible and capability.architecture == SM86_ARCHITECTURE:
        return FrameGenHint(
            _HINT_SM86_AUTO,
            status=FrameGenStatus.SM86_AUTO_DLSS_FG,
            family=capability.family,
            architecture=capability.architecture,
            auto_enable_dlss_fg=True,
            ngx_path_enabled=True,
            dlss_sr_supported=capability.dlss_sr_supported,
            native_dlss_fg_eligible=False,
            sm86_release=SM86_RELEASE,
            prerequisites=SM86_PREREQUISITES,
            prerequisites_verified=False,
            shader_heap_tier=capability.shader_heap_tier,
            gpu_names=capability.gpu_names,
            source=capability.source,
            detail=capability.detail,
        )

    if capability.family == RtxFamily.RTX_20:
        return FrameGenHint(
            _HINT_RTX_20_FSR,
            status=FrameGenStatus.FSR_F10_OPT_IN,
            family=capability.family,
            architecture=capability.architecture,
            auto_enable_dlss_fg=False,
            ngx_path_enabled=False,
            dlss_sr_supported=capability.dlss_sr_supported,
            native_dlss_fg_eligible=False,
            sm86_release=None,
            prerequisites=(),
            prerequisites_verified=False,
            shader_heap_tier=capability.shader_heap_tier,
            gpu_names=capability.gpu_names,
            source=capability.source,
            detail=capability.detail,
        )

    if capability.family in (RtxFamily.RTX_40, RtxFamily.RTX_50):
        auto_enable = capability.family == RtxFamily.RTX_50
        return FrameGenHint(
            _HINT_RTX_50 if auto_enable else _HINT_RTX_40,
            status=FrameGenStatus.NATIVE_AUTO_DLSS_FG if auto_enable else FrameGenStatus.NATIVE_DLSS_FG_OPT_IN,
            family=capability.family,
            architecture=capability.architecture,
            auto_enable_dlss_fg=auto_enable,
            ngx_path_enabled=False,
            dlss_sr_supported=capability.dlss_sr_supported,
            native_dlss_fg_eligible=True,
            sm86_release=None,
            prerequisites=(),
            prerequisites_verified=False,
            shader_heap_tier=capability.shader_heap_tier,
            gpu_names=capability.gpu_names,
            source=capability.source,
            detail=capability.detail,
        )

    return FrameGenHint(
        _HINT_FAIL_CLOSED,
        status=FrameGenStatus.OFF_UNKNOWN,
        family=capability.family,
        architecture=None,
        auto_enable_dlss_fg=False,
        ngx_path_enabled=False,
        dlss_sr_supported=False,
        native_dlss_fg_eligible=False,
        sm86_release=None,
        prerequisites=(),
        prerequisites_verified=False,
        shader_heap_tier=capability.shader_heap_tier,
        gpu_names=capability.gpu_names,
        source=capability.source,
        detail=capability.detail,
    )


def frame_generation_hint() -> FrameGenHint:
    """Return structured frame-generation guidance (``str`` subclass) for this PC."""
    try:
        return build_frame_generation_hint(detect_rtx_capability())
    except Exception as exc:  # noqa: BLE001 - public hint helper must never break caller
        logger.warning('failing frame-generation hint lookup unexpectedly: %s', exc)
        return FrameGenHint(
            _HINT_FAIL_CLOSED,
            status=FrameGenStatus.OFF_UNKNOWN,
            family=RtxFamily.UNKNOWN,
            detail=str(exc),
        )
