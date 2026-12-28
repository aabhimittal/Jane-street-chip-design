# SPDX-License-Identifier: Apache-2.0
"""Records nets once per clock and has sigrok's protocol decoders read the recording."""
import os
import shutil
import subprocess
import tempfile

import cocotb
from cocotb.triggers import RisingEdge

SIGROK = os.environ.get("SIGROK_CLI") or shutil.which("sigrok-cli")


class Recorder:
    def __init__(self, dut, **nets):
        self.names, self.nets, self.data = list(nets), list(nets.values()), bytearray()
        cocotb.start_soon(self._run(dut.clk))

    async def _run(self, clk):
        while True:
            await RisingEdge(clk)
            self.data.append(sum((str(n.value) == "1") << i for i, n in enumerate(self.nets)))

    def decode(self, decoder, annotation, **options):
        """Annotation texts, e.g. decode("uart", "rx-data", rx="tx", baudrate=115200)."""
        assert SIGROK, "sigrok-cli is not installed"
        chans = ",".join(f"{i}={n}" for i, n in enumerate(self.names))
        with tempfile.NamedTemporaryFile(suffix=".bin") as f:
            f.write(self.data)
            f.flush()
            out = subprocess.run(
                [SIGROK, "-I", f"binary:numchannels={len(self.names)}:samplerate=60000000", "-i", f.name, "-C", chans,
                 "-P", decoder + "".join(f":{k}={v}" for k, v in options.items()),
                 "-A", f"{decoder.split(',')[-1].split(':')[0]}={annotation}"],
                capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr
        return [line.split(": ", 1)[1] for line in out.stdout.splitlines()]
