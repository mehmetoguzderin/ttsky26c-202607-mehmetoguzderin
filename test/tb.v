`timescale 1ns / 1fs
`default_nettype none
module tb;
  localparam [19:0] DEFAULT_SCENE = 20'h32278;
  localparam [3:0] M_DELAY = 6, M_READY = 13;
  reg clk = 0, rst_n = 0, ena = 1, miso = 1, monitor_enable = 1, clock_enable = 1;
  reg [7:0] ui_in = 0;
  wire [7:0] uo_out, uio_out, uio_oe;
  wire [7:0] uio_in = {5'b0, miso, 2'b0};
`ifdef GL_TEST
  supply1 VPWR;
  supply0 VGND;
`endif
  integer failures = 0, checks = 0;
  reg sync_monitor_enable = 0;
  realtime last_hsync_transition = 0, last_vsync_transition = 0;

  tt_um_ttsky26c_vga_qspi dut (
`ifdef GL_TEST
      .VPWR(VPWR),
      .VGND(VGND),
`endif
      .ui_in(ui_in),
      .uo_out(uo_out),
      .uio_in(uio_in),
      .uio_out(uio_out),
      .uio_oe(uio_oe),
      .ena(ena),
      .clk(clk),
      .rst_n(rst_n)
  );
`ifdef SDF_ANNOTATE
  initial begin
    $sdf_annotate(`SDF_FILE, dut);
    $display("Completed final post-layout delay annotation from %s", `SDF_FILE);
  end
`endif
  always #19.860973 if (clock_enable) clk = ~clk;
  always @(uo_out[7])
    if (sync_monitor_enable) begin
      if (last_hsync_transition && $realtime - last_hsync_transition < 19.860973) begin
        failures = failures + 1;
        $display("FAIL: HSYNC pulse shorter than half a pixel clock");
      end
      last_hsync_transition = $realtime;
    end
  always @(uo_out[3])
    if (sync_monitor_enable) begin
      if (last_vsync_transition && $realtime - last_vsync_transition < 19.860973) begin
        failures = failures + 1;
        $display("FAIL: VSYNC pulse shorter than half a pixel clock");
      end
      last_vsync_transition = $realtime;
    end

  task automatic ck(input logic ok, input string what);
    begin
      checks = checks + 1;
      if (ok !== 1'b1) begin
        failures = failures + 1;
        $display("FAIL: %s", what);
      end
    end
  endtask

  function automatic [5:0] pixel(input [7:0] value);
    pixel = {value[0], value[4], value[1], value[5], value[2], value[6]};
  endfunction

  function automatic [7:0] crc8_byte(input [7:0] crc, input [7:0] data);
    integer bit_index;
    reg [7:0] value;
    begin
      value = crc ^ data;
      for (bit_index = 0; bit_index < 8; bit_index = bit_index + 1)
      value = value[7] ? {value[6:0], 1'b0} ^ 8'h07 : {value[6:0], 1'b0};
      crc8_byte = value;
    end
  endfunction

  function automatic [7:0] record_crc(input [31:0] value);
    record_crc = crc8_byte(crc8_byte(crc8_byte(crc8_byte(8'h00, value[31:24]), value[23:16]),
                                     value[15:8]), value[7:0]);
  endfunction

  function automatic [7:0] scene_crc(input [19:0] value);
    scene_crc = record_crc({8'h5a, 4'd0, value});
  endfunction

  /* Shared flash/PSRAM model. mode: 0=valid, 1=bad CRC, 2=absent/erased,
   * 3=stuck low, 4=two data-bit flips that cancel an XOR checksum. */
  reg [7:0] ram_a[0:4], ram_b[0:4];
  integer mode_a = 0, mode_b = 0, flash_mode = 0, dev = -1, bits = 0, bytes = 0;
  integer flash_reads = 0, flash_reset_enables = 0, flash_resets = 0, flash_step = 0;
  integer flash_sr1_reads = 0, flash_sr2_reads = 0;
  integer qpi_a_count = 0, qpi_b_count = 0;
  integer read_a = 0, read_b = 0, write_a = 0, write_b = 0, reset_a = 0, reset_b = 0;
  integer qn = 0;
  reg qpi_a = 1, qpi_b = 1, flash_reset_enable = 0;
  reg flash_busy_model = 0, flash_sus_model = 0;
  reg reset_enable_a = 0, reset_enable_b = 0;
  realtime last_a = 0, last_b = 0, low_flash = 0, low_a = 0, low_b = 0;
  realtime flash_reset_done = 0, miso_delay = 60.0;
  reg [7:0] shift = 0, command = 0, flash_color = 8'h2a;
  reg qok = 0;

  task automatic put_scene(input integer which, input [19:0] scene, input integer mode);
    reg [7:0] sum;
    begin
      sum = scene_crc(scene);
      if (which == 1) begin
        ram_a[0] = 8'h5a;
        ram_a[1] = {4'd0, scene[19:16]};
        ram_a[2] = scene[15:8];
        ram_a[3] = scene[7:0];
        ram_a[4] = mode == 1 ? sum ^ 1 : sum;
        mode_a   = mode;
        if (mode == 4) begin
          ram_a[2] = ram_a[2] ^ 1;
          ram_a[3] = ram_a[3] ^ 1;
        end
      end else begin
        ram_b[0] = 8'h5a;
        ram_b[1] = {4'd0, scene[19:16]};
        ram_b[2] = scene[15:8];
        ram_b[3] = scene[7:0];
        ram_b[4] = mode == 1 ? sum ^ 1 : sum;
        mode_b   = mode;
        if (mode == 4) begin
          ram_b[2] = ram_b[2] ^ 1;
          ram_b[3] = ram_b[3] ^ 1;
        end
      end
    end
  endtask

  task automatic counters;
    begin
      flash_reads = 0;
      flash_reset_enables = 0;
      flash_resets = 0;
      flash_step = 0;
      flash_sr1_reads = 0;
      flash_sr2_reads = 0;
      flash_reset_enable = 0;
      flash_reset_done = 0;
      qpi_a_count = 0;
      qpi_b_count = 0;
      read_a = 0;
      read_b = 0;
      write_a = 0;
      write_b = 0;
      reset_a = 0;
      reset_b = 0;
      reset_enable_a = 0;
      reset_enable_b = 0;
    end
  endtask

  task automatic start_tx(input integer d);
    begin
      if (d == 1 && last_a != 0) ck($realtime - last_a >= 60.0, "PSRAM A CS-high time");
      if (d == 2 && last_b != 0) ck($realtime - last_b >= 60.0, "PSRAM B CS-high time");
      if (d == 0) low_flash = $realtime;
      if (d == 1) low_a = $realtime;
      if (d == 2) low_b = $realtime;
      dev = d;
      bits = 0;
      bytes = 0;
      shift = 0;
      command = 0;
      qn = 0;
      qok = 1;
      miso = 1;
    end
  endtask

  task automatic response(input integer n);
    integer b, k, m, responding_dev;
    reg [7:0] value;
    begin
      responding_dev = dev;
      b = n / 8;
      k = 7 - (n % 8);
      value = 0;
      if (dev == 0) begin
        if (flash_mode == 2) value = 8'hff;
        else if (flash_mode == 3) value = 0;
        else if (command == 8'h05 && b == 1) value = {7'd0, flash_busy_model};
        else if (command == 8'h35 && b == 1) value = {flash_sus_model, 7'd0};
        else
          case (b)
            4: value = 8'h54;
            5: value = 8'h54;
            6: value = 8'h44;
            7: value = 8'h31;
            8: value = (flash_mode == 1 && flash_reads != 0) ? flash_color ^ 1 : flash_color;
            default: value = 0;
          endcase
      end else if (command == 8'h03 && b >= 4 && b <= 8) begin
        m = (dev == 1) ? mode_a : mode_b;
        if (m == 2) value = 8'hff;
        else if (m == 3) value = 0;
        else value = (dev == 1) ? ram_a[b-4] : ram_b[b-4];
      end
      #(miso_delay);
      if (dev == responding_dev) miso = value[k];
    end
  endtask

  task automatic byte_in(input integer b, input [7:0] value);
    begin
      if (b == 0) command = value;
      if (b >= 4 && b <= 8 && command == 8'h02) begin
        if (dev == 1 && mode_a != 2 && mode_a != 3) ram_a[b-4] = value;
        if (dev == 2 && mode_b != 2 && mode_b != 3) ram_b[b-4] = value;
      end
    end
  endtask

  task automatic finish_tx(input integer d);
    begin
      if (dev == d) begin
        if (d == 1) ck($realtime - low_a <= 8000.0, "PSRAM A maximum CS-low time");
        if (d == 2) ck($realtime - low_b <= 8000.0, "PSRAM B maximum CS-low time");
        if (d > 0 && ((d == 1 && qpi_a) || (d == 2 && qpi_b))) begin
          ck(qn == 2 && qok, d == 1 ? "PSRAM A QPI F5" : "PSRAM B QPI F5");
          if (qn == 2 && qok) begin
            if (d == 1) begin
              qpi_a = 0;
              qpi_a_count = qpi_a_count + 1;
            end else begin
              qpi_b = 0;
              qpi_b_count = qpi_b_count + 1;
            end
          end
        end else if (d == 0) begin
          case (command)
            8'h66: begin
              ck(bytes == 1, "flash reset-enable framing");
              ck(flash_step == 0, "flash reset starts with 66");
              flash_reset_enable = 1;
              flash_step = 1;
              flash_reset_enables = flash_reset_enables + 1;
            end
            8'h99: begin
              ck(bytes == 1, "flash reset framing");
              ck(flash_step == 1 && flash_reset_enable, "flash 66/99 order");
              flash_reset_enable = 0;
              flash_step = 2;
              flash_reset_done = $realtime;
              flash_resets = flash_resets + 1;
            end
            8'h03: begin
              ck(bytes == 9, "flash read framing");
              ck(flash_step == 2 || flash_step == 3, "flash reset/read order");
              if (flash_step == 2)
                ck(low_flash - flash_reset_done >= 30000.0, "flash reset recovery time");
              flash_step  = (flash_step == 2) ? 3 : 0;
              flash_reads = flash_reads + 1;
            end
            8'h05: begin
              ck(bytes == 2, "flash SR1 framing");
              flash_sr1_reads = flash_sr1_reads + 1;
            end
            8'h35: begin
              ck(bytes == 2, "flash SR2 framing");
              flash_sr2_reads = flash_sr2_reads + 1;
            end
            default: ck(0, "unexpected flash command");
          endcase
        end else
        if (bytes == 0) begin
        end else
          case (command)
            8'h66: begin
              ck(bytes == 1, "PSRAM reset-enable framing");
              if (d == 1) reset_enable_a = 1;
              else reset_enable_b = 1;
            end
            8'h99: begin
              ck(bytes == 1, "PSRAM reset framing");
              if (d == 1) begin
                ck(reset_enable_a, "PSRAM A 66/99");
                reset_enable_a = 0;
                reset_a = reset_a + 1;
              end else begin
                ck(reset_enable_b, "PSRAM B 66/99");
                reset_enable_b = 0;
                reset_b = reset_b + 1;
              end
            end
            8'h03: begin
              ck(bytes == 9, "PSRAM read framing");
              if (d == 1) read_a = read_a + 1;
              else read_b = read_b + 1;
            end
            8'h02: begin
              ck(bytes == 9, "PSRAM write framing");
              if (d == 1) begin
                write_a = write_a + 1;
                if (mode_a != 2 && mode_a != 3) mode_a = 0;
              end else begin
                write_b = write_b + 1;
                if (mode_b != 2 && mode_b != 3) mode_b = 0;
              end
            end
            default: ck(0, "unexpected PSRAM command");
          endcase
        if (d == 1) last_a = $realtime;
        if (d == 2) last_b = $realtime;
        dev  = -1;
        miso = 1;
      end
    end
  endtask

  always @(negedge uio_out[0]) if (monitor_enable) start_tx(0);
  always @(negedge uio_out[6]) if (monitor_enable) start_tx(1);
  always @(negedge uio_out[7]) if (monitor_enable) start_tx(2);
  always @(posedge uio_out[0]) if (monitor_enable) finish_tx(0);
  always @(posedge uio_out[6]) if (monitor_enable) finish_tx(1);
  always @(posedge uio_out[7]) if (monitor_enable) finish_tx(2);
  always @(posedge uio_out[3])
    if (monitor_enable && dev >= 0) begin : sample_bus
      reg [7:0] value;
      reg [3:0] nibble;
      if (dev > 0 && ((dev == 1 && qpi_a) || (dev == 2 && qpi_b))) begin
        nibble = {uio_out[5:4], uio_out[2:1]};
        if (!uio_oe[2] || (qn == 0 && nibble != 4'hf) || (qn == 1 && nibble != 4'h5)) qok = 0;
        qn = qn + 1;
      end else begin
        value = {shift[6:0], uio_out[1]};
        shift = value;
        if (bits % 8 == 7) begin
          byte_in(bits / 8, value);
          bytes = bytes + 1;
          shift = 0;
        end
        bits = bits + 1;
      end
    end
  always @(negedge uio_out[3])
    if (monitor_enable && dev >= 0 && !(dev > 0 && ((dev == 1 && qpi_a) || (dev == 2 && qpi_b))))
      response(bits);

  task automatic reset_dut;
    begin
      rst_n = 0;
      repeat (3) @(posedge clk);
      @(negedge clk);
      ck(uio_out == 8'hc1 && uio_oe == 8'hfb, "cold/reset PSRAM pin state");
      rst_n = 1;
      repeat (2) @(posedge clk);
      @(negedge clk);
    end
  endtask

  task automatic run_frame;
    integer i, x, y, hlow, vlow, sync_errors, blank_errors;
    begin
      hlow = 0;
      vlow = 0;
      sync_errors = 0;
      blank_errors = 0;
      last_hsync_transition = 0;
      last_vsync_transition = 0;
      sync_monitor_enable = 1;
      for (i = 1; i <= 420000; i = i + 1) begin
        @(negedge clk);
        x = i % 800;
        y = (i / 800) % 525;
        if (!uo_out[7]) hlow = hlow + 1;
        if (!uo_out[3]) vlow = vlow + 1;
        if (uo_out[7] !== !((x >= 656) && (x < 752)) || uo_out[3] !== !((y >= 490) && (y < 492)))
          sync_errors = sync_errors + 1;
        if ((x >= 640 || y >= 480) && pixel(uo_out) !== 0) blank_errors = blank_errors + 1;
        if (x == 0 && y == 0) ck(pixel(uo_out) == 6'h3f, "top-left color");
        if (x == 639 && y == 0) ck(pixel(uo_out) == 6'h0f, "top-right color");
        if (x == 0 && y == 479) ck(pixel(uo_out) == 6'h33, "bottom-left color");
        if (x == 639 && y == 479) ck(pixel(uo_out) == 0, "bottom-right color");
      end
      ck(hlow == 96 * 525 && vlow == 2 * 800 && sync_errors == 0, "800x525 sync timing");
      ck(blank_errors == 0, "640x480 active area");
      sync_monitor_enable = 0;
    end
  endtask

  task automatic wait_bus(input integer target_flash, input integer target_a,
                          input integer target_b);
    integer n;
    begin
      n = 0;
      while ((flash_reads<target_flash || qpi_a_count<target_a || qpi_b_count<target_b) && n<10000)
        begin
        @(posedge clk);
        n = n + 1;
      end
      ck(n < 10000, "memory transaction timeout");
    end
  endtask

  task automatic wait_memory(input integer target_read_a, input integer target_read_b,
                             input integer target_write_a, input integer target_write_b,
                             input integer limit);
    integer n;
    begin
      n = 0;
      while ((read_a<target_read_a || read_b<target_read_b ||
          write_a<target_write_a || write_b<target_write_b) && n<limit)
        begin
        @(posedge clk);
        n = n + 1;
      end
      ck(n < limit, "memory transaction timeout");
    end
  endtask

  function automatic scene_matches(input integer which, input [19:0] value);
    reg [7:0] sum;
    begin
      sum = scene_crc(value);
      if (which == 1)
        scene_matches=mode_a==0 && ram_a[0]==8'h5a && ram_a[1]=={4'd0,value[19:16]} &&
            ram_a[2]==value[15:8] && ram_a[3]==value[7:0] && ram_a[4]==sum;
      else
        scene_matches=mode_b==0 && ram_b[0]==8'h5a && ram_b[1]=={4'd0,value[19:16]} &&
            ram_b[2]==value[15:8] && ram_b[3]==value[7:0] && ram_b[4]==sum;
    end
  endfunction

  task automatic gp_bit(input logic value);
    begin
      ui_in[6] = value;
      repeat (3) @(posedge clk);
      ui_in[5] = 1;
      repeat (3) @(posedge clk);
      ui_in[5] = 0;
      repeat (3) @(posedge clk);
    end
  endtask

  task automatic gp_latch;
    begin
      ui_in[4] = 1;
      repeat (3) @(posedge clk);
      ui_in[4] = 0;
      repeat (3) @(posedge clk);
    end
  endtask

  task automatic gp_bit_async(input logic value, input integer phase_ns, input integer setup_ns);
    begin
      #(phase_ns);
      ui_in[6] = value;
      #(setup_ns);
      ui_in[5] = 1;
      #90;
      ui_in[5] = 0;
      #85;
    end
  endtask

  task automatic gp_latch_async(input integer phase_ns);
    begin
      #(phase_ns);
      ui_in[4] = 1;
      #90;
      ui_in[4] = 0;
      #85;
    end
  endtask

  task automatic report12(input [11:0] p0);
    integer i;
    begin
      for (i = 11; i >= 0; i = i - 1) gp_bit(p0[i]);
      gp_latch();
    end
  endtask

  task automatic report24(input [11:0] p0, input [11:0] p1);
    integer i;
    begin
      for (i = 11; i >= 0; i = i - 1) gp_bit(p1[i]);
      for (i = 11; i >= 0; i = i - 1) gp_bit(p0[i]);
      gp_latch();
    end
  endtask

  task automatic report12_async(input [11:0] p0);
    integer i;
    begin
      for (i = 11; i >= 0; i = i - 1) gp_bit_async(p0[i], (i * 7) % 31, 1 + (i % 3));
      gp_latch_async(13);
    end
  endtask

`ifdef GL_TEST
  reg [1:0] scan_reset_release = 0;
  reg [9:0] scan_h = 0, scan_v = 0;
  always @(posedge clk) begin
    if (!rst_n) scan_reset_release <= 0;
    else scan_reset_release <= {scan_reset_release[0], 1'b1};
    if (!rst_n || !scan_reset_release[1] || !ena) begin
      scan_h <= 0;
      scan_v <= 0;
    end else if (scan_h == 799) begin
      scan_h <= 0;
      scan_v <= (scan_v == 524) ? 0 : scan_v + 1'b1;
    end else scan_h <= scan_h + 1'b1;
  end

  task automatic pin_at(input integer x, input integer y, input [5:0] want, input string what);
    integer n;
    begin
      n = 0;
      while ((scan_h != x || scan_v != y) && n <= 420000) begin
        @(negedge clk);
        n = n + 1;
      end
      ck(n <= 420000 && pixel(uo_out) == want, what);
    end
  endtask
`endif

`ifndef GL_TEST
  task automatic tick_frame;
    begin
      @(negedge clk);
      force dut.h = 799;
      force dut.v = 524;
      @(posedge clk);
      #1;
      release dut.h;
      release dut.v;
    end
  endtask

  task automatic wait_ready;
    integer n;
    begin
      n = 0;
      while (dut.mem_state != M_READY && n < 10000) begin
        @(posedge clk);
        n = n + 1;
      end
      ck(n < 10000, "M_READY timeout");
    end
  endtask

  task automatic boot(input integer fm, input integer am, input integer bm, input [19:0] as,
                      input [19:0] bs);
    begin
      flash_mode = fm;
      qpi_a = 1;
      qpi_b = 1;
      put_scene(1, as, am);
      put_scene(2, bs, bm);
      counters();
      reset_dut();
      tick_frame();
      wait_bus(2, 1, 1);
      repeat (100) @(posedge clk);
      ck(flash_reset_enables == 1 && flash_resets == 1 && flash_step == 0,
         "cold flash reset and double read");
      ck(dut.mem_state == M_DELAY, "startup returns to delay");
      tick_frame();
      wait_ready();
    end
  endtask

  task at(input integer x, input integer y, input [5:0] want, input string what);
    begin
      force dut.h = x;
      force dut.v = y;
      #1;
      ck(pixel(uo_out) == want, what);
      release dut.h;
      release dut.v;
    end
  endtask

  function automatic [19:0] next0(input [19:0] s, input integer b);
    begin
      next0 = s;
      case (b)
        0:  next0[10] = 1;
        1:  next0[10] = 0;
        2:  next0[11] = ~s[11];
        3:  next0[9:8] = s[9:8] + 1;
        4:  next0[3:0] = (s[3:0] == 14) ? 1 : s[3:0] + 1;
        5:  next0[3:0] = (s[3:0] == 1) ? 14 : s[3:0] - 1;
        6:  next0[7:4] = (s[7:4] == 13) ? 1 : s[7:4] + 1;
        7:  next0[7:4] = (s[7:4] == 1) ? 13 : s[7:4] - 1;
        8:  next0[12] = ~s[12];
        9:  next0[12:0] = DEFAULT_SCENE[12:0];
        10: next0[7:0] = 8'h78;
        11: next0[9:8] = s[9:8] - 1;
      endcase
    end
  endfunction

  function automatic [19:0] next1(input [19:0] s, input integer b);
    begin
      next1 = s;
      case (b)
        0:  next1[18] = ~s[18];
        1:  next1[17] = ~s[17];
        2:  next1[19] = ~s[19];
        3:  next1[14:13] = s[14:13] + 1;
        4:  next1[16] = 1;
        5:  next1[16] = 0;
        8:  next1[15] = ~s[15];
        9:  next1[19:13] = DEFAULT_SCENE[19:13];
        11: next1[14:13] = s[14:13] - 1;
      endcase
    end
  endfunction

  task automatic crc_coverage;
    integer i, j;
    reg [7:0] expected;
    reg [31:0] record, corrupt;
    begin
      record   = {8'h5a, 4'd0, DEFAULT_SCENE};
      expected = record_crc(record);
      for (i = 0; i < 32; i = i + 1) begin
        corrupt = record ^ (32'b1 << i);
        ck(record_crc(corrupt) != expected, "CRC detects every single-bit record error");
      end
      for (i = 0; i < 32; i = i + 1) begin
        for (j = i + 1; j < 32; j = j + 1) begin
          corrupt = record ^ (32'b1 << i) ^ (32'b1 << j);
          ck(record_crc(corrupt) != expected, "CRC detects every double-bit record error");
        end
      end
    end
  endtask

  task rendering;
    integer s, extent;
    reg [19:0] scene;
    begin
      force dut.color = 6'h2a;
      force dut.phase = 1;
      for (s = 0; s < 4; s = s + 1) begin
        extent = (s + 1) * 8;
        scene = 0;
        scene[3:0] = 1;
        scene[7:4] = 1;
        scene[9:8] = s;
        force dut.scene = scene;
        at(32 + extent - 1, 32 + extent - 1, 6'h2a, "filled extent");
        at(32 + extent, 32 + extent - 1, 6'h3f, "filled boundary");
        scene[12] = 1;
        force dut.scene = scene;
        at(32 + extent - 1, 32 + extent / 2, 6'h2a, "outline right edge");
        at(32 + extent / 2, 32 + extent - 1, 6'h2a, "outline bottom edge");
      end
      scene = 0;
      scene[3:0] = 1;
      scene[7:4] = 1;
      scene[11] = 1;
      force dut.scene = scene;
      at(36, 32, 6'h2a, "8x8 pattern visible");
      at(32, 32, 6'h3f, "8x8 pattern gap");
      scene = 0;
      scene[17] = 1;
      force dut.scene = scene;
      at(80, 64, 6'h2a, "XOR wave color");
      at(80, 72, 6'h3f, "thin wave gap");
      scene[17] = 0;
      force dut.scene = scene;
      at(80, 64, 6'h15, "inverse wave color");
      scene[17] = 1;
      scene[19] = 1;
      force dut.scene = scene;
      at(80, 72, 6'h2a, "thick wave first row");
      at(80, 64, 6'h2a, "thick wave second row");
      scene = 0;
      scene[17] = 1;
      scene[18] = 1;
      force dut.scene = scene;
      at(128, 72, 6'h2a, "oriented wave");
      scene[18] = 0;
      force dut.scene = scene;
      at(128, 72, 6'h3f, "wave orientation gap");
      force dut.flash_ok = 1;
      force dut.ram_ok = 2'b01;
      force dut.present = 2'b10;
      force dut.stale = 0;
      at(8, 8, 6'h0c, "flash status block");
      at(16, 8, 6'h0c, "PSRAM A status block");
      at(24, 8, 6'h30, "PSRAM B status block");
      at(32, 8, 6'h15, "gamepad 1 status block");
      at(40, 8, 6'h0c, "gamepad 2 status block");
      at(48, 8, 6'h0c, "fresh-report status block");
      release dut.flash_ok;
      release dut.ram_ok;
      release dut.present;
      release dut.stale;
      release dut.scene;
      release dut.color;
      release dut.phase;
    end
  endtask

  task automatic controllers;
    integer b, i, resets_before;
    reg [19:0] s, want;
    reg [3:0] p, wantp;
    begin
      put_scene(1, DEFAULT_SCENE, 0);
      put_scene(2, DEFAULT_SCENE, 0);
      mode_a = 0;
      mode_b = 0;
      for (b = 0; b < 12; b = b + 1) begin
        s = DEFAULT_SCENE;
        if (b == 1) s[10] = 1;
        if (b == 9) s[12:0] = 13'h1555;
        if (b == 10) s[7:0] = 8'h11;
        @(negedge clk);
        dut.scene = s;
        dut.phase = 5;
        dut.mem_state = M_READY;
        dut.reinit = 0;
        want = next0(s, b);
        report12(12'b1 << b);
        wait_ready();
        ck(dut.scene == want, "gamepad 1 action");
      end
      for (b = 0; b < 12; b = b + 1) begin
        s = DEFAULT_SCENE;
        p = 5;
        if (b == 4) s[16] = 0;
        if (b == 9) s[19:13] = 7'h55;
        @(negedge clk);
        dut.scene = s;
        dut.phase = p;
        dut.mem_state = M_READY;
        dut.reinit = 0;
        want = next1(s, b);
        wantp = p;
        if (b == 6) wantp = p + 1;
        if (b == 7) wantp = p - 1;
        if (b == 9 || b == 10) wantp = 0;
        report24(0, 12'b1 << b);
        wait_ready();
        ck(dut.scene == want && dut.phase == wantp, "gamepad 2 action");
      end
      @(negedge clk);
      dut.scene = DEFAULT_SCENE;
      dut.mem_state = M_READY;
      report24(12'h804, 12'h801);
      wait_ready();
      ck(dut.scene[11] && dut.scene[18], "simultaneous controllers");
      @(negedge clk);
      dut.scene = DEFAULT_SCENE;
      dut.mem_state = M_READY;
      report12_async(12'h001);
      wait_ready();
      ck(dut.scene[10], "random-phase gamepad CDC report");
      report12(12'hfff);
      ck(!dut.present[0], "all-ones controller absent");
      report24(0, 0);
      ck(dut.present == 3, "24-bit controller report");
      for (i = 0; i < 13; i = i + 1) gp_bit(0);
      gp_latch();
      ck(dut.present == 3, "malformed report discarded");
      for (i = 0; i < 128; i = i + 1) tick_frame();
      ck(dut.present == 0, "stale controllers expire");

      resets_before = flash_resets;
      flash_busy_model = 1;
      @(negedge clk);
      dut.mem_state = M_READY;
      report24(12'h200, 12'h200);
      wait_ready();
      ck(flash_sr1_reads == 1 && flash_sr2_reads == 1 && flash_resets == resets_before,
         "warm reset blocked while flash BUSY");
      flash_busy_model = 0;
      flash_sus_model  = 1;
      @(negedge clk);
      dut.mem_state = M_READY;
      report24(12'h200, 12'h200);
      wait_ready();
      ck(flash_sr1_reads == 2 && flash_sr2_reads == 2 && flash_resets == resets_before,
         "warm reset blocked while flash suspended");
      flash_sus_model = 0;
      @(negedge clk);
      dut.mem_state = M_READY;
      qpi_a = 1;
      qpi_b = 1;
      report24(12'h200, 12'h200);
      wait_bus(flash_reads + 2, qpi_a_count + 1, qpi_b_count + 1);
      repeat (100) @(posedge clk);
      ck(
          flash_sr1_reads==3 && flash_sr2_reads==3 && flash_reset_enables==2 &&
         flash_resets==resets_before+1 && flash_step==0,
          "idle-gated warm flash reset and double read");
      ck(dut.reinit == 0 && dut.mem_state == M_DELAY, "dual SELECT reinitializes");
    end
  endtask

  task automatic flash_delay_phase;
    integer n;
    realtime started, elapsed;
    begin
      @(negedge clk);
      dev = -1;
      dut.mem_state = M_DELAY;
      dut.spi_byte = 3;
      dut.flash_reset = 1;
      dut.cs_n = 3'b111;
      dut.cs_wait = 1;
      dut.spi_sck = 0;
      dut.spi_bit = 0;
      dut.reinit = 0;
      dut.h = 799;
      started = $realtime;
      n = 0;
      while (uio_out[0] && n < 2000) begin
        @(posedge clk);
        #1;
        n = n + 1;
      end
      elapsed = $realtime - started;
      ck(n == 1602 && elapsed >= 63000.0 && elapsed < 65000.0,
         "minimum-phase flash reset recovery");
      @(negedge clk);
      dev   = -1;
      rst_n = 0;
      repeat (3) @(posedge clk);
      @(negedge clk);
      rst_n = 1;
    end
  endtask

  task automatic ena_safety;
    integer s, b;
    reg selected_safe, reset_edge_safe, first_release_safe;
    begin
      monitor_enable = 0;
      dev = -1;
      for (s = 0; s < 18; s = s + 1) begin
        for (b = 0; b < 8; b = b + 1) begin
          @(negedge clk);
          dut.mem_state = s;
          dut.cs_n = 3'b010;
          dut.spi_sck = b[0];
          dut.spi_bit = b;
          ena = 0;
          #1;
          ck(uo_out == 0 && uio_out == 8'hc1 && uio_oe == 0,
             "ena immediately isolates every memory state and bit phase");
          ena = 1;
        end
      end
      @(negedge clk);
      dut.mem_state = 7;
      dut.cs_n = 3'b110;
      dut.spi_sck = 1;
      ena = 0;
      clock_enable = 0;
      #80;
      ck(
          uo_out == 0 && uio_out == 8'hc1 && uio_oe == 0 && dut.mem_state == 7 &&
          dut.cs_n == 3'b110 && dut.spi_sck,
          "ena isolates stale transaction state without a clock");
      rst_n = 0;
      ena   = 1;
      #1;
      selected_safe = uo_out == 0 && uio_out == 8'hc1 && uio_oe == 8'hfb &&
          dut.mem_state == 7 && dut.cs_n == 3'b110 && dut.spi_sck;
      #1;
      clk = 1;
      #1;
      reset_edge_safe = uo_out == 0 && uio_out == 8'hc1 && uio_oe == 8'hfb &&
          dut.mem_state == M_DELAY && dut.cs_n == 3'b111 && !dut.spi_sck && dut.reinit;
      #1;
      clk   = 0;
      rst_n = 1;
      #1;
      clk = 1;
      #1;
      first_release_safe = dut.reset_release == 2'b01 && uo_out == 0 &&
          uio_out == 8'hc1 && uio_oe == 8'hfb && dut.mem_state == M_DELAY;
      #1;
      clk = 0;
      #1;
      clk = 1;
      #1;
      ck(
          selected_safe && reset_edge_safe && first_release_safe &&
          dut.reset_release == 2'b11 && uo_out == 8'hff && uio_out == 8'hc1 &&
          uio_oe == 8'hfb && dut.mem_state == M_DELAY && dut.cs_n == 3'b111 && !dut.spi_sck,
          "reset-active selection releases only after two clean clocks");
      #1;
      clk = 0;
      clock_enable = 1;
      monitor_enable = 1;
      reset_dut();
    end
  endtask

  task automatic reset_states;
    integer s;
    begin
      for (s = 0; s < 18; s = s + 1) begin
        @(negedge clk);
        dut.mem_state = s;
        dut.cs_n = 3'b010;
        dut.spi_sck = 1;
        rst_n = 0;
        #1;
        ck(uio_out == 8'hc1 && uio_oe == 8'hfb, "safe reset during memory state");
        @(posedge clk);
        #1;
        ck(dut.mem_state == M_DELAY && dut.cs_n == 3'b111 && !dut.spi_sck, "state reset");
        @(negedge clk);
        rst_n = 1;
      end
    end
  endtask
`endif

  task automatic done;
    integer fd;
    begin
      fd = $fopen("results.xml", "w");
      if (failures)
        $fwrite(
            fd,
            "<testsuites><testsuite name=\"RTL regression\" tests=\"1\" failures=\"%0d\" checks=\"%0d\"><testcase name=\"design-specific regression\"><failure>%0d of %0d checks failed</failure></testcase></testsuite></testsuites>\n",
            failures,
            checks,
            failures,
            checks
        );
      else
        $fwrite(
            fd,
            "<testsuites><testsuite name=\"RTL regression\" tests=\"1\" checks=\"%0d\"><testcase name=\"design-specific regression\"/></testsuite></testsuites>\n",
            checks
        );
      $fclose(fd);
      $display("%0d checks, %0d failures", checks, failures);
      $finish;
    end
  endtask

  initial begin
    put_scene(1, 20'h23456, 0);
    put_scene(2, 20'h12345, 0);
    counters();
    reset_dut();
`ifdef GL_TEST
    run_frame();
    wait_memory(1, 2, 1, 1, 450000);
    ck(
        miso_delay==60.0 && flash_reset_enables==1 && flash_resets==1 && flash_reads==2 &&
       flash_step==0 && qpi_a_count==1 && qpi_b_count==1 && reset_a==1 && reset_b==1,
        "gate-level 60 ns delayed cold startup");
    ck(read_a == 1 && read_b == 2 && write_a == 1 && write_b == 1 && scene_matches(1, 20'h12345
       ) && scene_matches(2, 20'h12345), "gate-level initial B load and A/B mirror verify");
    pin_at(8, 8, 6'h0c, "gate-level flash status");
    pin_at(16, 8, 6'h0c, "gate-level PSRAM A status");
    pin_at(24, 8, 6'h0c, "gate-level PSRAM B status");
    pin_at(164, 132, 6'h2a, "gate-level loaded scene");

    report12(12'h001);
    wait_memory(2, 3, 2, 2, 10000);
    ck(scene_matches(1, 20'h12745) && scene_matches(2, 20'h12745),
       "gate-level controller change written and verified to A/B");
    pin_at(164, 134, 6'h15, "gate-level controller-modified scene");

    put_scene(1, 20'h2468a, 1);
    put_scene(2, 20'h13579, 1);
    qpi_a = 1;
    qpi_b = 1;
    report24(12'h200, 12'h200);
    wait_memory(4, 5, 3, 3, 450000);
    ck(
        flash_sr1_reads==1 && flash_sr2_reads==1 && flash_reset_enables==2 &&
       flash_resets==2 && flash_reads==4 && flash_step==0 &&
       qpi_a_count==2 && qpi_b_count==2 && reset_a==2 && reset_b==2,
        "gate-level warm dual-SELECT reinitialization");
    ck(read_a == 4 && read_b == 5 && write_a == 3 && write_b == 3 && scene_matches(1, DEFAULT_SCENE
       ) && scene_matches(2, DEFAULT_SCENE), "gate-level corrupt-both default repair and verify");
    pin_at(16, 8, 6'h0c, "gate-level repaired PSRAM A status");
    pin_at(24, 8, 6'h0c, "gate-level repaired PSRAM B status");
    pin_at(260, 228, 6'h2a, "gate-level repaired default scene");
`else
    run_frame();
    ck(dut.phase == 2, "first full-frame wave advance");
    run_frame();
    ck(dut.phase == 4, "second full-frame wave advance");
    wait_ready();
    ck(
        miso_delay==60.0 && flash_reset_enables==1 && flash_resets==1 && flash_reads==2 &&
       flash_step==0 && qpi_a_count==1 && qpi_b_count==1 && reset_a==1 && reset_b==1,
        "unknown-mode startup recovery");
    ck(dut.flash_ok && dut.color == 6'h2a && dut.scene == 20'h12345, "flash and PSRAM B load");
    ck(write_a == 1 && write_b == 1 && read_a == 1 && read_b == 2 && dut.ram_ok == 3,
       "A/B mirror verify");
    at(164, 132, 6'h2a, "loaded object color");
    rendering();
    boot(1, 0, 0, DEFAULT_SCENE, DEFAULT_SCENE);
    ck(!dut.flash_ok && dut.color == 6'h38, "double-read fallback");
    at(260, 228, 6'h38, "double-read fallback pixel");
    boot(2, 0, 0, DEFAULT_SCENE, DEFAULT_SCENE);
    ck(!dut.flash_ok && dut.color == 6'h38, "absent flash fallback");
    boot(3, 0, 0, DEFAULT_SCENE, DEFAULT_SCENE);
    ck(!dut.flash_ok && dut.color == 6'h38, "stuck flash fallback");
    miso_delay = 1.5;
    boot(0, 0, 1, 20'h2468a, 20'h13579);
    ck(dut.flash_ok && dut.scene == 20'h2468a && dut.ram_ok == 3,
       "1.5 ns MISO; corrupt B falls back to A");
    boot(0, 0, 4, 20'h2468a, 20'h13579);
    ck(dut.flash_ok && dut.scene == 20'h2468a && dut.ram_ok == 3,
       "CRC rejects equal-bit data errors that cancel XOR");
    miso_delay = 39.0;
    boot(0, 1, 2, 20'h2468a, 20'h13579);
    ck(dut.flash_ok && dut.scene == DEFAULT_SCENE && dut.ram_ok == 2'b01,
       "39 ns MISO; absent B/corrupt A defaults and repairs A");
    miso_delay = 60.0;
    boot(0, 2, 1, 20'h2468a, 20'h13579);
    ck(dut.flash_ok && dut.scene == DEFAULT_SCENE && dut.ram_ok == 2'b10,
       "60 ns MISO; corrupt B/absent A defaults and repairs B");
    boot(0, 3, 3, 20'h2468a, 20'h13579);
    ck(dut.scene == DEFAULT_SCENE && dut.ram_ok == 0, "stuck PSRAM defaults without stalling");
    miso_delay = 80.0;
    boot(0, 0, 0, 20'h2468a, 20'h13579);
    ck(!dut.flash_ok && dut.color == 6'h38 && dut.scene == DEFAULT_SCENE && dut.ram_ok == 0,
       "80 ns late MISO fails closed");
    miso_delay = 60.0;
    crc_coverage();
    controllers();
    flash_delay_phase();
    ena_safety();
    reset_states();
`endif
    done();
  end
endmodule
`default_nettype wire
