/* Copyright (c) 2026 TTSKY26c VGA/QSPI contributors
 * SPDX-License-Identifier: Apache-2.0
*/
`ifdef RTL_SIM
`timescale 1ns / 1ps
`endif
`default_nettype none
module tt_um_ttsky26c_vga_qspi (
    input wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input wire ena,
    input wire clk,
    input wire rst_n
);
  localparam [19:0] DEFAULT_SCENE = 20'h32278;
  localparam [5:0] FALLBACK_COLOR = 6'h38;
  localparam [4:0] M_CFG1 = 0, M_CFG2 = 1, M_RENA = 2, M_RSTA = 3,
      M_RENB = 4, M_RSTB = 5, M_DELAY = 6, M_READB = 7, M_READA = 8,
      M_WRITEA = 9, M_VERA = 10, M_WRITEB = 11, M_VERB = 12,
      M_READY = 13, M_QPIA = 14, M_QPIB = 15, M_SR1 = 16, M_SR2 = 17;

  reg [9:0] h, v;
  (* ASYNC_REG = "TRUE" *) reg [1:0] reset_release;
  (* ASYNC_REG = "TRUE" *) reg [1:0] gp_latch_sync, gp_clock_sync, gp_data_sync;
  reg gp_latch_old, gp_clock_old, gp_sample_pending, gp_report_pending;
  reg [5:0] gp_first, gp_second;
  reg [4:0] gp_bits;
  reg [6:0] stale;
  reg [1:0] present, ram_ok;
  reg flash_ok, flash_reset, flash_busy, reinit;
  reg [19:0] scene;
  reg [3:0] phase, spi_byte;
  reg [4:0] mem_state;
  reg [5:0] color;
  reg good;
  reg [7:0] spi_crc;
  reg [6:0] spi_shift;
  reg spi_sck, cs_wait;
  reg [2:0] spi_bit, cs_n;
  reg [5:0] pixel;
  reg hsync, vsync;

  wire frame_tick = (h == 10'd799) && (v == 10'd524);
  wire active = (h < 10'd640) && (v < 10'd480);
  wire [9:0] next_h = (h == 10'd799) ? 10'd0 : h + 1'b1;
  wire [9:0] next_v = (h == 10'd799) ? ((v == 10'd524) ? 10'd0 : v + 1'b1) : v;
  wire next_hsync = ~((next_h >= 10'd656) && (next_h < 10'd752));
  wire next_vsync = ~((next_v >= 10'd490) && (next_v < 10'd492));
  wire gp_latch_rise = gp_latch_sync[1] && !gp_latch_old;
  wire gp_clock_rise = gp_clock_sync[1] && !gp_clock_old;
  wire report_24 = gp_bits == 5'd24;
  wire [5:0] pad0_summary = report_24 ? gp_second : gp_first;
  wire [5:0] pad1_summary = report_24 ? gp_first : 6'h1f;

  wire in_cell = active && (|scene[3:0]) &&
      (h[9:5] == {1'b0, scene[3:0]}) && (v[8:5] == scene[7:4]);
  wire size_mask = (scene[9:8] == 2'd3) ||
      ((scene[9:8] == 2'd2) && !(h[4] && h[3]) && !(v[4] && v[3])) ||
      ((scene[9:8] == 2'd1) && !h[4] && !v[4]) ||
      ((scene[9:8] == 2'd0) && !(|h[4:3]) && !(|v[4:3]));
  wire cell_edge = !(|h[4:2]) || (h[4:0] >= {scene[9:8], 3'b100}) ||
      !(|v[4:2]) || (v[4:0] >= {scene[9:8], 3'b100});
  wire obj_pixel = in_cell && size_mask &&
      (!scene[11] || ((scene[9:8] == 0) ? (h[2] ^ v[2]) : (h[3] ^ v[3]))) &&
      (!scene[12] || cell_edge);
  wire [4:0] wave_a = scene[18] ? {v[3], v[4], v[5], v[6], v[7]} : h[7:3];
  wire [4:0] wave_b = scene[18] ? h[7:3] : v[7:3];
  wire [4:0] wave_level = wave_a ^ {phase, scene[19]};
  wire wave_pixel = active && (h >= 10'd16) && (h < 10'd624) &&
      (v >= 10'd16) && (v < 10'd464) &&
      ((wave_b == wave_level) || (scene[19] && (wave_b == (wave_level ^ 5'd1))));
  wire [5:0] other_color = color ^ 6'h3f;

  wire flash_tx = (mem_state == M_CFG1) || (mem_state == M_CFG2);
  wire status_tx = (mem_state == M_SR1) || (mem_state == M_SR2);
  wire flash_bus_tx = flash_tx || status_tx;
  wire qpi_tx = (mem_state == M_QPIA) || (mem_state == M_QPIB);
  wire reset_tx = (mem_state >= M_RENA) && (mem_state <= M_RSTB);
  wire load_tx = (mem_state == M_READB) || (mem_state == M_READA);
  wire verify_tx = (mem_state == M_VERA) || (mem_state == M_VERB);
  wire read_tx = load_tx || verify_tx;
  wire write_tx = (mem_state == M_WRITEA) || (mem_state == M_WRITEB);
  wire a_tx = (mem_state == M_QPIA) || (mem_state == M_RENA) || (mem_state == M_RSTA) ||
      (mem_state == M_READA) || (mem_state == M_WRITEA) ||
      (mem_state == M_VERA);
  wire tx_state = (mem_state != M_DELAY) && (mem_state != M_READY);
  wire [3:0] last_byte = status_tx ? 4'd1 : (reset_tx || qpi_tx || flash_reset) ? 4'd0 : 4'd8;
  wire spi_busy = cs_n != 3'b111;
  wire [7:0] rx_done = {spi_shift, uio_in[2]};
  wire sane_scene = (scene[3:0] != 0) && (scene[3:0] <= 4'd14) &&
      (scene[7:4] != 0) && (scene[7:4] <= 4'd13);
  wire valid_ram = good && (spi_crc == rx_done) && sane_scene;
  wire _unused = &{ui_in[7], ui_in[3:0], uio_in[7:3], uio_in[1:0], 1'b0};

  function [7:0] tx_value;
    input [3:0] n;
    input flash, status, status_two, reading, writing, reset_enable;
    begin
      if (status) begin
        tx_value = (n == 0) ? (status_two ? 8'h35 : 8'h05) : 8'h00;
      end else if (flash || reading) begin
        tx_value = (n == 0) ? 8'h03 : 8'h00;
      end else if (writing) begin
        case (n)
          0: tx_value = 8'h02;
          4: tx_value = 8'h5a;
          5: tx_value = {4'd0, scene[19:16]};
          6: tx_value = scene[15:8];
          7: tx_value = scene[7:0];
          8: tx_value = spi_crc;
          default: tx_value = 8'h00;
        endcase
      end else begin
        tx_value = reset_enable ? 8'h66 : 8'h99;
      end
    end
  endfunction

  wire [7:0] tx_now = tx_value(
      spi_byte,
      flash_tx && !flash_reset,
      status_tx,
      mem_state == M_SR2,
      read_tx,
      write_tx,
      (flash_reset && (mem_state == M_CFG1)) || (mem_state == M_RENA) || (mem_state == M_RENB)
  );
  wire spi_mosi = tx_now[spi_bit];
  wire crc_feedback = spi_crc[7] ^ (write_tx ? spi_mosi : uio_in[2]);
  wire [3:0] qpi_data = (spi_bit != 0) ? 4'hf : 4'h5;

  always @* begin
    pixel = 0;
    if (active) begin
      case ({
        v < 10'd240, h < 10'd320
      })
        2'b11:   pixel = 6'h3f;
        2'b10:   pixel = 6'h0f;
        2'b01:   pixel = 6'h33;
        default: pixel = 6'h00;
      endcase
      if (wave_pixel) pixel = scene[17] ? color : other_color;
      if (obj_pixel) pixel = scene[10] ? other_color : color;
      if (v[9:3] == 7'd1) begin
        case (h[9:3])
          7'd1: pixel = flash_ok ? 6'h0c : 6'h30;
          7'd2: pixel = ram_ok[0] ? 6'h0c : 6'h30;
          7'd3: pixel = ram_ok[1] ? 6'h0c : 6'h30;
          7'd4: pixel = present[0] ? 6'h0c : 6'h15;
          7'd5: pixel = present[1] ? 6'h0c : 6'h15;
          7'd6: pixel = (stale != 7'h7f) ? 6'h0c : 6'h30;
          default: begin
          end
        endcase
      end
    end
  end

  assign uo_out = ena && rst_n && reset_release[1] ?
      {hsync, pixel[0], pixel[2], pixel[4], vsync, pixel[1], pixel[3], pixel[5]} : 8'h00;
  assign uio_out = (!ena || !rst_n || !reset_release[1] || reinit) ? 8'hc1 : qpi_tx ?
      {cs_n[2:1], qpi_data[3:2], spi_sck, qpi_data[1:0], cs_n[0]} :
      {cs_n[2:1], 2'b11, spi_sck, 1'b0, spi_mosi, cs_n[0]};
  assign uio_oe = !ena ? 8'h00 :
      (rst_n && reset_release[1] && !reinit && qpi_tx && spi_busy) ? 8'hff : 8'hfb;

  always @(posedge clk) begin
    if (!rst_n) reset_release <= 0;
    else reset_release <= {reset_release[0], 1'b1};

    if (!rst_n || !reset_release[1] || !ena) begin
      h <= 0;
      v <= 0;
      hsync <= 1;
      vsync <= 1;
      gp_latch_sync <= 0;
      gp_clock_sync <= 0;
      gp_data_sync <= 0;
      gp_latch_old <= 0;
      gp_clock_old <= 0;
      gp_sample_pending <= 0;
      gp_report_pending <= 0;
      gp_first <= 6'h1f;
      gp_second <= 6'h1f;
      gp_bits <= 0;
      stale <= 7'h7f;
      present <= 0;
      ram_ok <= 0;
      flash_ok <= 0;
      flash_reset <= 0;
      flash_busy <= 0;
      reinit <= 1;
      scene <= DEFAULT_SCENE;
      phase <= 0;
      mem_state <= M_DELAY;
      spi_byte <= 0;
      color <= FALLBACK_COLOR;
      good <= 0;
      spi_crc <= 0;
      spi_shift <= 0;
      spi_sck <= 0;
      cs_wait <= 0;
      spi_bit <= 0;
      cs_n <= 3'b111;
    end else begin
      gp_latch_sync <= {gp_latch_sync[0], ui_in[4]};
      gp_clock_sync <= {gp_clock_sync[0], ui_in[5]};
      gp_data_sync <= {gp_data_sync[0], ui_in[6]};
      gp_latch_old <= gp_latch_sync[1];
      gp_clock_old <= gp_clock_sync[1];

      h <= next_h;
      v <= next_v;
      hsync <= next_hsync;
      vsync <= next_vsync;
      if (frame_tick) begin
        if (stale != 7'h7f) stale <= stale + 1'b1;
        else present <= 0;
        if (!scene[15]) begin
          if (scene[16]) phase <= phase + {2'd0, scene[14:13]} + 1'b1;
          else phase <= phase - {2'd0, scene[14:13]} - 1'b1;
        end
      end

      if (gp_latch_rise) gp_report_pending <= 1;

      if (gp_sample_pending) begin
        if (gp_bits < 5'd24) begin
          if (gp_bits < 5'd12) begin
            gp_first[4] <= gp_first[4] & gp_data_sync[1];
            if (gp_bits == 5'd2) gp_first[5] <= gp_data_sync[1];
            if (gp_data_sync[1]) gp_first[3:0] <= 4'd11 - gp_bits[3:0];
          end else begin
            gp_second[4] <= gp_second[4] & gp_data_sync[1];
            if (gp_bits == 5'd14) gp_second[5] <= gp_data_sync[1];
            if (gp_data_sync[1]) gp_second[3:0] <= 4'd7 - gp_bits[3:0];
          end
          gp_bits <= gp_bits + 1'b1;
        end else begin
          gp_bits <= 5'd31;
        end
        gp_sample_pending <= 0;
      end else if (gp_latch_rise || gp_report_pending) begin
        if ((gp_bits == 5'd12) || (gp_bits == 5'd24)) begin
          present <= {~pad1_summary[4], ~pad0_summary[4]};
          stale   <= 0;
          if (mem_state == M_READY) begin
            if (pad0_summary[5] && !pad0_summary[4] && pad1_summary[5] && !pad1_summary[4]) begin
              mem_state <= M_SR1;
            end else begin
              if (!pad0_summary[4])
                case (pad0_summary[3:0])
                  4'd0: begin
                    scene[10] <= 1;
                    mem_state <= M_WRITEA;
                  end
                  4'd1: begin
                    scene[10] <= 0;
                    mem_state <= M_WRITEA;
                  end
                  4'd2: begin
                    scene[11] <= ~scene[11];
                    mem_state <= M_WRITEA;
                  end
                  4'd3: begin
                    scene[9:8] <= scene[9:8] + 1'b1;
                    mem_state  <= M_WRITEA;
                  end
                  4'd4: begin
                    scene[3:0] <= (scene[3:0] == 4'd14) ? 4'd1 : scene[3:0] + 1'b1;
                    mem_state  <= M_WRITEA;
                  end
                  4'd5: begin
                    scene[3:0] <= (scene[3:0] == 4'd1) ? 4'd14 : scene[3:0] - 1'b1;
                    mem_state  <= M_WRITEA;
                  end
                  4'd6: begin
                    scene[7:4] <= (scene[7:4] == 4'd13) ? 4'd1 : scene[7:4] + 1'b1;
                    mem_state  <= M_WRITEA;
                  end
                  4'd7: begin
                    scene[7:4] <= (scene[7:4] == 4'd1) ? 4'd13 : scene[7:4] - 1'b1;
                    mem_state  <= M_WRITEA;
                  end
                  4'd8: begin
                    scene[12] <= ~scene[12];
                    mem_state <= M_WRITEA;
                  end
                  4'd9: begin
                    scene[12:0] <= DEFAULT_SCENE[12:0];
                    mem_state   <= M_WRITEA;
                  end
                  4'd10: begin
                    scene[7:0] <= 8'h78;
                    mem_state  <= M_WRITEA;
                  end
                  4'd11: begin
                    scene[9:8] <= scene[9:8] - 1'b1;
                    mem_state  <= M_WRITEA;
                  end
                  default: begin
                  end
                endcase
              if (!pad1_summary[4])
                case (pad1_summary[3:0])
                  4'd0: begin
                    scene[18] <= ~scene[18];
                    mem_state <= M_WRITEA;
                  end
                  4'd1: begin
                    scene[17] <= ~scene[17];
                    mem_state <= M_WRITEA;
                  end
                  4'd2: begin
                    scene[19] <= ~scene[19];
                    mem_state <= M_WRITEA;
                  end
                  4'd3: begin
                    scene[14:13] <= scene[14:13] + 1'b1;
                    mem_state <= M_WRITEA;
                  end
                  4'd4: begin
                    scene[16] <= 1;
                    mem_state <= M_WRITEA;
                  end
                  4'd5: begin
                    scene[16] <= 0;
                    mem_state <= M_WRITEA;
                  end
                  4'd6:  phase <= phase + 1'b1;
                  4'd7:  phase <= phase - 1'b1;
                  4'd8: begin
                    scene[15] <= ~scene[15];
                    mem_state <= M_WRITEA;
                  end
                  4'd9: begin
                    scene[19:13] <= DEFAULT_SCENE[19:13];
                    phase <= 0;
                    mem_state <= M_WRITEA;
                  end
                  4'd10: phase <= 0;
                  4'd11: begin
                    scene[14:13] <= scene[14:13] - 1'b1;
                    mem_state <= M_WRITEA;
                  end
                  default: begin
                  end
                endcase
            end
          end
        end
        gp_first <= 6'h1f;
        gp_second <= 6'h1f;
        gp_bits <= 0;
        gp_report_pending <= 0;
      end else if (gp_clock_rise) begin
        gp_sample_pending <= 1;
      end

      case (mem_state)
        M_DELAY:
        if (spi_byte != 0) begin
          if (h == 10'd799) begin
            if (spi_byte == 1) begin
              spi_byte <= 0;
              flash_reset <= 0;
              mem_state <= M_CFG1;
            end else begin
              spi_byte <= spi_byte - 1'b1;
            end
          end
        end else if (frame_tick) begin
          mem_state <= reinit ? M_CFG1 : M_READB;
          if (reinit) flash_reset <= 1;
          reinit <= 0;
        end
        M_READY:
        if (reinit) begin
          reinit <= 0;
          flash_ok <= 0;
          ram_ok <= 0;
          color <= FALLBACK_COLOR;
          flash_reset <= 1;
          mem_state <= M_CFG1;
        end
        default: begin
        end
      endcase

      if (cs_wait) begin
        cs_wait <= 0;
      end else if (!spi_busy && tx_state) begin
        spi_sck <= 0;
        spi_bit <= qpi_tx ? 3'd1 : 3'd7;
        spi_byte <= 0;
        spi_crc <= 0;
        spi_shift <= 0;
        cs_n <= flash_bus_tx ? 3'b110 : a_tx ? 3'b101 : 3'b011;
        if (flash_bus_tx || read_tx) good <= 1;
      end else if (spi_busy) begin
        if (!spi_sck) begin
          spi_sck <= 1;
        end else begin
          spi_sck   <= 0;
          spi_shift <= rx_done[6:0];
          if ((read_tx || write_tx) && (spi_byte >= 4) && (spi_byte <= 7)) begin
            spi_crc <= {
              spi_crc[6:2], spi_crc[1] ^ crc_feedback, spi_crc[0] ^ crc_feedback, crc_feedback
            };
          end
          if (spi_bit != 0) begin
            spi_bit <= spi_bit - 1'b1;
          end else begin
            if (flash_tx) begin
              case (spi_byte)
                4: if (rx_done != 8'h54) good <= 0;
                5: if (rx_done != 8'h54) good <= 0;
                6: if (rx_done != 8'h44) good <= 0;
                7: if (rx_done != 8'h31) good <= 0;
                default: begin
                end
              endcase
            end
            if (read_tx) begin
              case (spi_byte)
                4: if (rx_done != 8'h5a) good <= 0;
                5:
                if (load_tx) begin
                  scene[19:16] <= rx_done[3:0];
                  if (|rx_done[7:4]) good <= 0;
                end else if (rx_done != {4'd0, scene[19:16]}) good <= 0;
                6: if (load_tx) scene[15:8] <= rx_done;
 else if (rx_done != scene[15:8]) good <= 0;
                7: if (load_tx) scene[7:0] <= rx_done;
 else if (rx_done != scene[7:0]) good <= 0;
                default: begin
                end
              endcase
            end
            if (spi_byte == last_byte) begin
              cs_n <= 3'b111;
              cs_wait <= 1;
              case (mem_state)
                M_CFG1: begin
                  if (!flash_reset) begin
                    flash_ok <= good && !(|rx_done[7:6]);
                    color <= rx_done[5:0];
                  end
                  mem_state <= M_CFG2;
                end
                M_CFG2: begin
                  if (flash_reset) begin
                    spi_byte  <= 3;
                    mem_state <= M_DELAY;
                  end else begin
                    if (!(flash_ok && good && !(|rx_done[7:6]) && (color == rx_done[5:0]))) begin
                      flash_ok <= 0;
                      color <= FALLBACK_COLOR;
                    end
                    mem_state <= M_QPIA;
                  end
                end
                M_QPIA:   mem_state <= M_RENA;
                M_RENA:   mem_state <= M_RSTA;
                M_RSTA:   mem_state <= M_QPIB;
                M_QPIB:   mem_state <= M_RENB;
                M_RENB:   mem_state <= M_RSTB;
                M_RSTB:   mem_state <= M_DELAY;
                M_READB: begin
                  if (valid_ram) mem_state <= M_WRITEA;
                  else begin
                    scene <= DEFAULT_SCENE;
                    mem_state <= M_READA;
                  end
                end
                M_READA: begin
                  if (!valid_ram) scene <= DEFAULT_SCENE;
                  mem_state <= M_WRITEA;
                end
                M_WRITEA: mem_state <= M_VERA;
                M_VERA: begin
                  ram_ok[0] <= valid_ram;
                  mem_state <= M_WRITEB;
                end
                M_WRITEB: mem_state <= M_VERB;
                M_VERB: begin
                  ram_ok[1] <= valid_ram;
                  mem_state <= M_READY;
                end
                M_SR1: begin
                  flash_busy <= rx_done[0];
                  mem_state  <= M_SR2;
                end
                M_SR2: begin
                  if (!flash_busy && !rx_done[7]) begin
                    flash_ok <= 0;
                    ram_ok <= 0;
                    color <= FALLBACK_COLOR;
                    flash_reset <= 1;
                    mem_state <= M_CFG1;
                  end else begin
                    mem_state <= M_READY;
                  end
                end
                default:  mem_state <= M_READY;
              endcase
            end else begin
              spi_byte  <= spi_byte + 1'b1;
              spi_bit   <= 3'd7;
              spi_shift <= 0;
            end
          end
        end
      end
    end
  end
endmodule
`default_nettype wire
