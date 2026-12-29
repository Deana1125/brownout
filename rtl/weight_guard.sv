// Read path for a 256-bit line of 32 int8 weights.
//
// Only the top TOP bits of each weight are covered by SECDED. The covered bits
// of 64/TOP neighbouring weights form one codeword, so a line needs TOP/2
// decoders (TOP = 2 or 8) instead of the four that full protection needs.
// An uncorrectable codeword zeroes its weights: a missing weight does less harm
// than a wildly wrong one.

module weight_guard #(
    parameter int TOP = 2
) (
    input  logic                clk,
    input  logic                rst_n,
    input  logic                in_valid,
    input  logic [255:0]        in_line,
    input  logic [4*TOP-1:0]    in_check,
    output logic                out_valid,
    output logic [255:0]        out_line,
    output logic [TOP/2-1:0]    out_corrected,
    output logic [TOP/2-1:0]    out_zeroed
);
  localparam int WORDS = TOP / 2;    // codewords per line
  localparam int PER   = 64 / TOP;   // weights per codeword

  logic [255:0]     line_c;
  logic [WORDS-1:0] corr_c, bad_c;

  for (genvar w = 0; w < WORDS; w++) begin : g_word
    logic [63:0] cw, fixed;
    for (genvar i = 0; i < PER; i++) begin : g_weight
      localparam int LO = 8 * (w * PER + i);
      for (genvar b = 0; b < TOP; b++) begin : g_top
        // Codeword bit i*TOP+b holds weight bit 7-b, matching faults.py.
        assign cw[i*TOP+b]      = in_line[LO+7-b];
        assign line_c[LO+7-b]   = fixed[i*TOP+b] & ~bad_c[w];
      end
      for (genvar b = 0; b < 8 - TOP; b++) begin : g_low
        assign line_c[LO+b] = in_line[LO+b] & ~bad_c[w];
      end
    end
    secded_dec u_dec (
        .rdata(cw), .rcheck(in_check[8*w+:8]),
        .data(fixed), .corrected(corr_c[w]), .uncorrectable(bad_c[w])
    );
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) out_valid <= 1'b0;
    else        out_valid <= in_valid;
  end
  always_ff @(posedge clk) begin
    if (in_valid) begin
      out_line      <= line_c;
      out_corrected <= corr_c;
      out_zeroed    <= bad_c;
    end
  end
endmodule
