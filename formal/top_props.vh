// Included at the end of src/project.v when FORMAL is defined. SPDX-License-Identifier: Apache-2.0
  // Whatever is loaded and running, a pin in open-drain mode is never driven high.
  integer f_i;
  always @(posedge clk)
    for (f_i = 0; f_i < 8; f_i = f_i + 1)
      if (umode[2*f_i+:2] == 2'd3) assert (!(uio_oe[f_i] & uio_out[f_i]));
