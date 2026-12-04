"""S2 DCM probe B. All logic lives in the shared til_dcm_probe package."""

from til_dcm_probe.plugin import DcmProbePlugin


class TilDcmProbeB(DcmProbePlugin):
    """Probe B: reports the redacted shape of the selected DCM connection."""

    TOOL_NAME = "TilDcmProbeB"
