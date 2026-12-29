// Exhaustive over error positions: all 72 single and all 2556 double errors,
// for several data words.
module tb_secded;
  logic [63:0] d, r, q;
  logic [7:0]  c, rc;
  logic        corr, bad;
  logic [71:0] e;
  int fails = 0, singles = 0, doubles = 0;
  secded_enc enc (.data(d), .check(c));
  secded_dec dec (.rdata(r), .rcheck(rc), .data(q), .corrected(corr), .uncorrectable(bad));
  assign {rc, r} = {c, d} ^ e;
  initial begin
    for (int t = 0; t < 20; t++) begin
      d = (t == 0) ? 64'h0 : (t == 1) ? ~64'h0 : {$urandom, $urandom};
      e = 0; #1;
      if (q !== d || corr || bad) fails++;
      for (int i = 0; i < 72; i++) begin
        e = 72'b1 << i; #1; singles++;
        if (q !== d || !corr || bad) fails++;
        for (int j = i + 1; j < 72; j++) begin
          e = (72'b1 << i) | (72'b1 << j); #1; doubles++;
          if (corr || !bad) fails++;
        end
      end
    end
    $display("singles=%0d doubles=%0d fails=%0d", singles, doubles, fails);
    $finish;
  end
endmodule
