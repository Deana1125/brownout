// Replays lines produced by the Python fault model and prints what the RTL reads.
module tb_guard;
  parameter int TOP = 2;
  logic clk = 0, rst_n = 0, in_valid = 0, out_valid;
  logic [255:0] in_line, out_line;
  logic [4*TOP-1:0] in_check;
  logic [TOP/2-1:0] corr, zeroed;
  int fd, n;
  weight_guard #(.TOP(TOP)) dut (.clk, .rst_n, .in_valid, .in_line, .in_check,
      .out_valid, .out_line, .out_corrected(corr), .out_zeroed(zeroed));
  always #5 clk = ~clk;
  initial begin
    string path;
    if (!$value$plusargs("vec=%s", path)) $fatal(1, "need +vec=");
    fd = $fopen(path, "r");
    @(negedge clk) rst_n = 1;
    while ($fscanf(fd, "%h %h", in_line, in_check) == 2) begin
      in_valid = 1;
      @(negedge clk);
      if (!out_valid) $fatal(1, "no output");
      $display("%064h", out_line);
    end
    $finish;
  end
endmodule
