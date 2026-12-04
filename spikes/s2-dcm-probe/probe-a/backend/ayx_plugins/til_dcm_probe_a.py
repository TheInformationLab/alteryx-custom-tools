"""S2 DCM probe A. All logic lives in the shared til_dcm_probe package."""

from til_dcm_probe.plugin import DcmProbePlugin


class TilDcmProbeA(DcmProbePlugin):
    """Probe A: reports the redacted shape of the selected DCM connection."""

    TOOL_NAME = "TilDcmProbeA"
