// Generated; do not edit.
module tt_um_ttsky26c_vga_qspi (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    uio_oe,
    input  wire       ena,
    clk,
    rst_n
);

  reg  [ 2:0] cs_n;
  reg  [ 2:0] spi_bit;
  reg         spi_sck;
  reg  [ 7:0] spi_crc;
  reg  [ 5:0] color;
  reg  [ 3:0] spi_byte;
  reg  [ 4:0] mem_state;
  reg  [ 3:0] phase;
  reg  [19:0] scene;
  reg         reinit;
  reg         flash_reset;
  reg         flash_ok;
  reg  [ 1:0] ram_ok;
  reg  [ 1:0] present;
  reg  [ 6:0] stale;
  reg         vsync;
  reg         hsync;
  reg  [ 9:0] v;
  reg  [ 9:0] h;
  (* ASYNC_REG = "TRUE" *)reg  [ 1:0] reset_release;
  wire        _GEN;
  wire        _GEN_0;
  wire        _GEN_1;
  wire [ 4:0] _GEN_2;
  wire        _GEN_3;
  wire [ 4:0] wave_b;
  wire [ 4:0] wave_level;
  wire        _GEN_4;
  wire        _GEN_5;
  wire        _GEN_6;
  wire        _GEN_7;
  wire        status_tx;
  wire        _GEN_8;
  wire        _GEN_9;
  wire        _GEN_10;
  wire        _GEN_11;
  wire        _GEN_12;
  wire        _GEN_13;
  wire        _GEN_14;
  wire        _GEN_15;
  wire        _GEN_16;
  wire        _GEN_17;
  wire        _GEN_18;
  wire        _GEN_19;
  wire [31:0] _GEN_20;
  wire        _GEN_21;
  wire        _GEN_22;
  wire        _GEN_23;
  wire [ 7:0] _GEN_24;
  wire        _GEN_25;
  wire        _GEN_26;
  wire        _GEN_27;
  wire        _GEN_28;
  wire        _GEN_29;
  wire        _GEN_30;
  wire        _GEN_31;
  wire [ 7:0] _GEN_32;
  wire        _GEN_33;
  wire [ 3:0] _GEN_34;
  wire [ 1:0] _GEN_35;
  wire        _GEN_36;
  wire        _GEN_37;
  wire [ 5:0] _GEN_38;
  wire        _GEN_39;
  wire        _GEN_40;
  wire        _GEN_41;
  wire        _GEN_42;
  wire        _GEN_43;
  wire        _GEN_44;
  wire        _GEN_45;
  wire        _GEN_46;
  wire        _GEN_47;
  wire        _GEN_48;
  wire        _GEN_49;
  wire        _GEN_50;
  wire        _GEN_51;
  wire        _GEN_52;
  wire        _GEN_53;
  wire        _GEN_54;
  wire        _GEN_55;
  wire        _GEN_56;
  wire        _GEN_57;
  wire        _GEN_58;
  wire [ 5:0] _GEN_59;
  (* ASYNC_REG = "TRUE" *)reg  [ 1:0] gp_latch_sync;
  (* ASYNC_REG = "TRUE" *)reg  [ 1:0] gp_clock_sync;
  (* ASYNC_REG = "TRUE" *)reg  [ 1:0] gp_data_sync;
  reg         gp_latch_old;
  reg         gp_clock_old;
  reg         gp_sample_pending;
  reg         gp_report_pending;
  reg  [ 5:0] gp_first;
  reg  [ 5:0] gp_second;
  reg  [ 4:0] gp_bits;
  reg         flash_busy;
  reg         good;
  reg  [ 6:0] spi_shift;
  reg         cs_wait;
  wire        _GEN_60;
  wire        _GEN_61;
  wire        _GEN_62;
  wire [ 9:0] _GEN_63;
  wire [ 9:0] _GEN_64;
  wire [ 9:0] _GEN_65;
  wire        _GEN_66;
  wire        report_24;
  wire [ 5:0] _GEN_67;
  wire [ 5:0] _GEN_68;
  wire        _GEN_69;
  wire [ 7:0] _GEN_70;
  wire        _GEN_71;
  wire        _GEN_72;
  wire        _GEN_73;
  wire        _GEN_74;
  wire        _GEN_75;
  wire        _GEN_76;
  wire        _GEN_77;
  wire        _GEN_78;
  wire        _GEN_79;
  wire        _GEN_80;
  wire        _GEN_81;
  wire        _GEN_82;
  wire        _GEN_83;
  wire        _GEN_84;
  wire        _GEN_85;
  wire        _GEN_86;
  wire        _GEN_87;
  wire        _GEN_88;
  wire        _GEN_89;
  wire        _GEN_90;
  wire        _GEN_91;
  wire        _GEN_92;
  wire        _GEN_93;
  wire        _GEN_94;
  wire        _GEN_95;
  wire        _GEN_96;
  wire        _GEN_97;
  wire        _GEN_98;
  wire        _GEN_99;
  wire        _GEN_100;
  wire        _GEN_101;
  wire        _GEN_102;
  wire        _GEN_103;
  wire        _GEN_104;
  wire        _GEN_105;
  wire        _GEN_106;
  wire        _GEN_107;
  wire        _GEN_108;
  wire        _GEN_109;
  wire        _GEN_110;
  wire        _GEN_111;
  wire        _GEN_112;
  wire        _GEN_113;
  wire        _GEN_114;
  wire        _GEN_115;
  wire        _GEN_116;
  wire        _GEN_117;
  wire        _GEN_118;
  wire        _GEN_119;
  wire        _GEN_120;
  wire        _GEN_121;
  wire        _GEN_122;
  wire        _GEN_123;
  wire        _GEN_124;
  wire        _GEN_125;
  wire        _GEN_126;
  wire        _GEN_127;
  wire        _GEN_128;
  wire        _GEN_129;
  wire        _GEN_130;
  wire        _GEN_131;
  wire        _GEN_132;
  wire        _GEN_133;
  wire        _GEN_134;
  wire        _GEN_135;
  wire        _GEN_136;
  wire        _GEN_137;
  wire        _GEN_138;
  wire        _GEN_139;
  wire        _GEN_140;
  wire        _GEN_141;
  wire        _GEN_142;
  wire        _GEN_143;
  wire        _GEN_144;
  wire        _GEN_145;
  wire        _GEN_146;
  wire        _GEN_147;
  wire        _GEN_148;
  wire        _GEN_149;
  wire        _GEN_150;
  wire        _GEN_151;
  wire        _GEN_152;
  wire        _GEN_153;
  wire        _GEN_154;
  wire        _GEN_155;
  wire        _GEN_156;
  wire        _GEN_157;
  wire        _GEN_158;
  wire        _GEN_159;
  wire        _GEN_160;
  wire        _GEN_161;
  wire        _GEN_162;
  wire        _GEN_163;
  wire        _GEN_164;
  wire        _GEN_165;
  wire        _GEN_166;
  wire        _GEN_167;
  wire        _GEN_168;
  wire        _GEN_169;
  wire        _GEN_170;
  wire        _GEN_171;
  wire        _GEN_172;
  wire        _GEN_173;
  wire        _GEN_174;
  wire        _GEN_175;
  wire        _GEN_176;
  wire        _GEN_177;
  wire        _GEN_178;
  wire        _GEN_179;
  wire        _GEN_180;
  wire        _GEN_181;
  wire        _GEN_182;
  wire        _GEN_183;
  wire        _GEN_184;
  wire        _GEN_185;
  wire        _GEN_186;
  wire        _GEN_187;
  wire        _GEN_188;
  wire        _GEN_189;
  wire        _GEN_190;
  wire        _GEN_191;
  wire        _GEN_192;
  wire        _GEN_193;
  wire        _GEN_194;
  wire        _GEN_195;
  wire        _GEN_196;
  wire        _GEN_197;
  wire        _GEN_198;
  wire        _GEN_199;
  wire        _GEN_200;
  wire        _GEN_201;
  wire        _GEN_202;
  wire        _GEN_203;
  wire        _GEN_204;
  wire        _GEN_205;
  wire        _GEN_206;
  wire        _GEN_207;
  wire        _GEN_208;
  wire        _GEN_209;
  wire        _GEN_210;
  wire        _GEN_211;
  wire        _GEN_212;
  wire        _GEN_213;
  wire        _GEN_214;
  wire        _GEN_215;
  wire        _GEN_216;
  wire        _GEN_217;
  wire        _GEN_218;
  wire        _GEN_219;
  wire        _GEN_220;
  wire        _GEN_221;
  wire        _GEN_222;
  wire        _GEN_223;
  wire        _GEN_224;
  wire        _GEN_225;
  wire        _GEN_226;
  wire        _GEN_227;
  wire        _GEN_228;
  wire        _GEN_229;
  wire        _GEN_230;
  wire        _GEN_231;
  wire        _GEN_232;
  wire        _GEN_233;
  wire        _GEN_234;
  wire        _GEN_235;
  wire        _GEN_236;
  wire        _GEN_237;
  wire        _GEN_238;
  wire        _GEN_239;
  wire        _GEN_240;
  wire        _GEN_241;
  wire        _GEN_242;
  wire        _GEN_243;
  wire        _GEN_244;
  wire        _GEN_245;
  wire        _GEN_246;
  wire        _GEN_247;
  wire        _GEN_248;
  wire        _GEN_249;
  wire        _GEN_250;
  wire        _GEN_251;
  wire        _GEN_252;
  wire        _GEN_253;
  wire        _GEN_254;
  wire        _GEN_255;
  wire        _GEN_256;
  wire        _GEN_257;
  wire        _GEN_258;
  wire        _GEN_259;
  wire [ 5:0] _GEN_260;
  wire        _GEN_261;
  wire        _GEN_262;
  wire        _GEN_263;
  wire        _GEN_264;
  wire        _GEN_265;
  wire        _GEN_266;
  wire        _GEN_267;
  wire        _GEN_268;
  wire        _GEN_269;
  wire        _GEN_270;
  wire        _GEN_271;
  wire        _GEN_272;
  wire        _GEN_273;
  wire        _GEN_274;
  wire        _GEN_275;
  wire        _GEN_276;
  wire        _GEN_277;
  wire        _GEN_278;
  wire        _GEN_279;
  wire        _GEN_280;
  wire        _GEN_281;
  wire        _GEN_282;
  wire        _GEN_283;
  wire        _GEN_284;
  wire        _GEN_285;
  wire        _GEN_286;
  wire        _GEN_287;
  wire        _GEN_288;
  wire        _GEN_289;
  wire        _GEN_290;
  wire        _GEN_291;
  wire        _GEN_292;
  wire        _GEN_293;
  wire        _GEN_294;
  wire        _GEN_295;
  wire        _GEN_296;
  wire        _GEN_297;
  wire        _GEN_298;
  wire        _GEN_299;
  wire        _GEN_300;
  wire        _GEN_301;
  wire        _GEN_302;
  wire        _GEN_303;
  wire        _GEN_304;
  wire        _GEN_305;
  wire        _GEN_306;
  wire        _GEN_307;
  wire        _GEN_308;
  wire        _GEN_309;
  wire        _GEN_310;
  wire        _GEN_311;
  wire        _GEN_312;
  wire        _GEN_313;
  wire        _GEN_314;
  wire        _GEN_315;
  wire        _GEN_316;
  wire        _GEN_317;
  wire        _GEN_318;
  wire        _GEN_319;
  wire        _GEN_320;
  wire        _GEN_321;
  wire        _GEN_322;
  wire        _GEN_323;
  wire        _GEN_324;
  wire        _GEN_325;
  wire        _GEN_326;
  wire        _GEN_327;
  wire        _GEN_328;
  wire        _GEN_329;
  wire        _GEN_330;
  wire        _GEN_331;
  wire        _GEN_332;
  wire        _GEN_333;
  wire        _GEN_334;
  wire        _GEN_335;
  wire        _GEN_336;
  wire        _GEN_337;
  wire        _GEN_338;
  wire        _GEN_339;
  wire        _GEN_340;
  wire        _GEN_341;
  wire        _GEN_342;
  wire        _GEN_343;
  wire        _GEN_344;
  wire        _GEN_345;
  wire        _GEN_346;
  wire        _GEN_347;
  wire        _GEN_348;
  wire        _GEN_349;
  wire        _GEN_350;
  wire        _GEN_351;
  wire        _GEN_352;
  wire        _GEN_353;
  wire        _GEN_354;
  wire        _GEN_355;
  wire        _GEN_356;
  wire        _GEN_357;
  wire        _GEN_358;
  wire        _GEN_359;
  wire        _GEN_360;
  wire        _GEN_361;
  wire        _GEN_362;
  wire        _GEN_363;
  wire        _GEN_364;
  wire        _GEN_365;
  wire        _GEN_366;
  wire        _GEN_367;
  wire        _GEN_368;
  wire        _GEN_369;
  wire        _GEN_370;
  wire        _GEN_371;
  wire        _GEN_372;
  wire        _GEN_373;
  wire        _GEN_374;
  wire        _GEN_375;
  wire        _GEN_376;
  wire        _GEN_377;
  wire        _GEN_378;
  wire        _GEN_379;
  wire        _GEN_380;
  wire        _GEN_381;
  wire        _GEN_382;
  wire        _GEN_383;
  wire        _GEN_384;
  wire        _GEN_385;
  wire        _GEN_386;
  wire        _GEN_387;
  wire        _GEN_388;
  wire        _GEN_389;
  wire        _GEN_390;
  wire        _GEN_391;
  wire        _GEN_392;
  wire        _GEN_393;
  wire        _GEN_394;
  wire        _GEN_395;
  wire        _GEN_396;
  wire        _GEN_397;
  wire        _GEN_398;
  wire        _GEN_399;
  wire        _GEN_400;
  wire        _GEN_401;
  wire        _GEN_402;
  wire        _GEN_403;
  wire        _GEN_404;
  wire        _GEN_405;
  wire        _GEN_406;
  wire        _GEN_407;
  wire        _GEN_408;
  wire [ 1:0] _GEN_409;
  wire        _GEN_410;
  wire [ 5:0] _GEN_411;
  wire        _GEN_412;
  wire [19:0] _GEN_413;
  wire [19:0] _GEN_414;
  wire [19:0] _GEN_415;
  wire [ 3:0] _GEN_416;
  wire [ 3:0] _GEN_417;
  wire        _GEN_418;
  wire [ 4:0] _GEN_419;
  wire [ 4:0] _GEN_420;
  wire [ 4:0] _GEN_421;
  wire [ 3:0] _GEN_422;
  wire        _GEN_423;
  wire        _GEN_424;
  wire        _GEN_425;
  wire [ 7:0] _GEN_426;
  assign _GEN = h < 10'h280 & v < 10'h1E0;
  assign _GEN_0 = |(scene[3:0]);
  assign _GEN_1 = scene[9:8] == 2'h0;
  assign _GEN_2 = {scene[9:8], 3'h4};
  assign _GEN_3 =
    _GEN & _GEN_0 & h[9:5] == {1'h0, scene[3:0]} & v[8:5] == scene[7:4]
    & ((&(scene[9:8])) | scene[9:8] == 2'h2 & ~(h[4] & h[3]) & ~(v[4] & v[3])
       | scene[9:8] == 2'h1 & ~(h[4]) & ~(v[4]) | _GEN_1 & h[4:3] == 2'h0
       & v[4:3] == 2'h0) & (~(scene[11]) | (_GEN_1 ? h[2] ^ v[2] : h[3] ^ v[3]))
    & (~(scene[12]) | h[4:2] == 3'h0 | h[4:0] >= _GEN_2 | v[4:2] == 3'h0
       | v[4:0] >= _GEN_2);
  assign wave_b = scene[18] ? h[7:3] : v[7:3];
  assign wave_level = (scene[18] ? {v[3], v[4], v[5], v[6], v[7]} : h[7:3]) ^ {phase, scene[19]};
  assign _GEN_4 =
    _GEN & (|(h[9:4])) & h < 10'h270 & (|(v[9:4])) & v < 10'h1D0
    & (wave_b == wave_level | scene[19] & wave_b == (wave_level ^ 5'h1));
  assign _GEN_5 = mem_state == 5'h0;
  assign _GEN_6 = _GEN_5 | mem_state == 5'h1;
  assign _GEN_7 = mem_state == 5'h11;
  assign status_tx = mem_state == 5'h10 | _GEN_7;
  assign _GEN_8 = mem_state == 5'hE;
  assign _GEN_9 = _GEN_8 | mem_state == 5'hF;
  assign _GEN_10 = mem_state == 5'h8;
  assign _GEN_11 = mem_state == 5'h7 | _GEN_10;
  assign _GEN_12 = mem_state == 5'hA;
  assign _GEN_13 = _GEN_11 | _GEN_12 | mem_state == 5'hC;
  assign _GEN_14 = mem_state == 5'h9;
  assign _GEN_15 = _GEN_14 | mem_state == 5'hB;
  assign _GEN_16 = mem_state == 5'h2;
  assign _GEN_17 = cs_n != 3'h7;
  assign _GEN_18 = spi_byte == 4'h0;
  assign _GEN_19 = _GEN_6 & ~flash_reset | _GEN_13;
  assign _GEN_20 = {28'h0, spi_byte};
  assign _GEN_21 = _GEN_20 === 32'h0;
  assign _GEN_22 = _GEN_20 === 32'h4;
  assign _GEN_23 = _GEN_20 === 32'h5;
  assign _GEN_24 = {4'h0, scene[19:16]};
  assign _GEN_25 = _GEN_20 === 32'h6;
  assign _GEN_26 = _GEN_20 === 32'h7;
  assign _GEN_27 = ~_GEN_19 & ~status_tx;
  assign _GEN_28 = _GEN_15 & _GEN_27;
  assign _GEN_29 = ~_GEN_21 & _GEN_28;
  assign _GEN_30 = ~_GEN_22 & _GEN_29;
  assign _GEN_31 = ~_GEN_23 & _GEN_30;
  assign _GEN_32 =
    (~_GEN_15 & _GEN_27
       ? (flash_reset & _GEN_5 | _GEN_16 | mem_state == 5'h4 ? 8'h66 : 8'h99)
       : status_tx
           ? (_GEN_18 ? (_GEN_7 ? 8'h35 : 8'h5) : 8'h0)
           : _GEN_19 & ~status_tx
               ? (_GEN_18 ? 8'h3 : 8'h0)
               : _GEN_28 & _GEN_21
                   ? 8'h2
                   : _GEN_29 & _GEN_22
                       ? 8'h5A
                       : _GEN_23 & _GEN_30
                           ? _GEN_24
                           : _GEN_25 & _GEN_31
                               ? scene[15:8]
                               : _GEN_26 & ~_GEN_25 & _GEN_31
                                   ? scene[7:0]
                                   : _GEN_20 === 32'h8 ? spi_crc : 8'h0) >> spi_bit;
  assign _GEN_33 = |spi_bit;
  assign _GEN_34 = _GEN_33 ? 4'hF : 4'h5;
  assign _GEN_35 = {v < 10'hF0, h < 10'h140};
  assign _GEN_36 = _GEN_35 === 2'h3;
  assign _GEN_37 = _GEN_35 === 2'h2;
  assign _GEN_38 =
    _GEN_3
      ? {6{scene[10]}} ^ color
      : _GEN_4
          ? {6{~(scene[17])}} ^ color
          : ~_GEN_36 & _GEN_37
              ? 6'hF
              : _GEN_37 | _GEN_36 ? 6'h3F : _GEN_35 === 2'h1 ? 6'h33 : 6'h0;
  assign _GEN_39 = v[9:3] == 7'h1;
  assign _GEN_40 = h[9:3] === 7'h1;
  assign _GEN_41 = h[9:3] === 7'h2;
  assign _GEN_42 = h[9:3] === 7'h3;
  assign _GEN_43 = h[9:3] === 7'h4;
  assign _GEN_44 = ~_GEN_42 & ~_GEN_41 & _GEN_43;
  assign _GEN_45 = h[9:3] === 7'h5;
  assign _GEN_46 = ~_GEN_43 & ~_GEN_42 & _GEN_45;
  assign _GEN_47 = h[9:3] === 7'h6;
  assign _GEN_48 = stale != 7'h7F;
  assign _GEN_49 = ~_GEN_36 & _GEN;
  assign _GEN_50 = ~_GEN_37 & _GEN_49 | _GEN_37 & _GEN_49 | _GEN_36 & _GEN;
  assign _GEN_51 = _GEN_4 & _GEN_50 | ~_GEN_4 & _GEN_50;
  assign _GEN_52 = _GEN_3 & _GEN_51 | ~_GEN_3 & _GEN_51;
  assign _GEN_53 = _GEN_39 & _GEN_52;
  assign _GEN_54 = ~_GEN_40 & _GEN_53;
  assign _GEN_55 = ~_GEN_41 & _GEN_54;
  assign _GEN_56 = ~_GEN_42 & _GEN_55;
  assign _GEN_57 = ~_GEN_43 & _GEN_56;
  assign _GEN_58 = ~_GEN_45 & _GEN_57;
  assign _GEN_59 =
    _GEN_47 & _GEN_58
      ? (_GEN_48 ? 6'hC : 6'h30)
      : _GEN_52 & ~_GEN_39
          ? _GEN_38
          : _GEN_40 & _GEN_53
              ? (flash_ok ? 6'hC : 6'h30)
              : _GEN_43 & _GEN_56 | _GEN_41 & _GEN_54
                  ? ((_GEN_44 ? present[0] : ram_ok[0]) ? 6'hC : _GEN_44 ? 6'h15 : 6'h30)
                  : _GEN_45 & _GEN_57 | _GEN_42 & _GEN_55
                      ? ((_GEN_46 ? present[1] : ram_ok[1])
                           ? 6'hC
                           : _GEN_46 ? 6'h15 : 6'h30)
                      : _GEN_58 & ~_GEN_47 ? _GEN_38 : 6'h0;
  assign _GEN_60 = h == 10'h31F;
  assign _GEN_61 = v == 10'h20C;
  assign _GEN_62 = _GEN_60 & _GEN_61;
  assign _GEN_63 = h + 10'h1;
  assign _GEN_64 = _GEN_60 ? 10'h0 : _GEN_63;
  assign _GEN_65 = _GEN_60 ? (_GEN_61 ? 10'h0 : v + 10'h1) : v;
  assign _GEN_66 = gp_latch_sync[1] & ~gp_latch_old;
  assign report_24 = gp_bits == 5'h18;
  assign _GEN_67 = report_24 ? gp_second : gp_first;
  assign _GEN_68 = report_24 ? gp_first : 6'h1F;
  assign _GEN_69 = _GEN_6 | status_tx;
  assign _GEN_70 = {spi_shift, uio_in[2]};
  assign _GEN_71 =
    good & spi_crc == _GEN_70 & _GEN_0 & scene[3:0] != 4'hF & (|(scene[7:4]))
    & scene[7:5] != 3'h7;
  assign _GEN_72 = ~rst_n | ~(reset_release[1]) | ~ena;
  assign _GEN_73 = ~_GEN_48 & _GEN_62 | _GEN_48 & _GEN_62;
  assign _GEN_74 = ~(scene[15]) & _GEN_73;
  assign _GEN_75 = scene[16] & _GEN_74;
  assign _GEN_76 = ~(scene[16]) & _GEN_74;
  assign _GEN_77 = _GEN_73 & scene[15];
  assign _GEN_78 = _GEN_77 | _GEN_76 | _GEN_75;
  assign _GEN_79 = _GEN_78 & _GEN_48;
  assign _GEN_80 = _GEN_66 | gp_report_pending;
  assign _GEN_81 = gp_bits[4:3] != 2'h3;
  assign _GEN_82 = gp_bits == 5'hC | gp_bits == 5'h18;
  assign _GEN_83 = mem_state == 5'hD;
  assign _GEN_84 = _GEN_67[5] & ~(_GEN_67[4]) & _GEN_68[5] & ~(_GEN_68[4]);
  assign _GEN_85 = _GEN_67[3:0] === 4'h0;
  assign _GEN_86 = _GEN_67[3:0] === 4'h1;
  assign _GEN_87 = _GEN_67[3:0] === 4'h2;
  assign _GEN_88 = _GEN_67[3:0] === 4'h3;
  assign _GEN_89 = _GEN_67[3:0] === 4'h4;
  assign _GEN_90 = _GEN_67[3:0] === 4'h5;
  assign _GEN_91 = _GEN_67[3:0] === 4'h6;
  assign _GEN_92 = _GEN_67[3:0] === 4'h7;
  assign _GEN_93 = _GEN_67[3:0] === 4'h8;
  assign _GEN_94 = _GEN_67[3:0] === 4'h9;
  assign _GEN_95 = _GEN_67[3:0] === 4'hA;
  assign _GEN_96 = _GEN_67[3:0] === 4'hB;
  assign _GEN_97 = _GEN_85 & ~(_GEN_67[4]);
  assign _GEN_98 = ~_GEN_85 & ~(_GEN_67[4]);
  assign _GEN_99 = _GEN_86 & _GEN_98;
  assign _GEN_100 = ~_GEN_86 & _GEN_98;
  assign _GEN_101 = _GEN_87 & _GEN_100;
  assign _GEN_102 = ~_GEN_87 & _GEN_100;
  assign _GEN_103 = _GEN_88 & _GEN_102;
  assign _GEN_104 = ~_GEN_88 & _GEN_102;
  assign _GEN_105 = _GEN_89 & _GEN_104;
  assign _GEN_106 = ~_GEN_89 & _GEN_104;
  assign _GEN_107 = _GEN_90 & _GEN_106;
  assign _GEN_108 = ~_GEN_90 & _GEN_106;
  assign _GEN_109 = _GEN_91 & _GEN_108;
  assign _GEN_110 = ~_GEN_91 & _GEN_108;
  assign _GEN_111 = _GEN_92 & _GEN_110;
  assign _GEN_112 = ~_GEN_92 & _GEN_110;
  assign _GEN_113 = _GEN_93 & _GEN_112;
  assign _GEN_114 = ~_GEN_93 & _GEN_112;
  assign _GEN_115 = _GEN_94 & _GEN_114;
  assign _GEN_116 = ~_GEN_94 & _GEN_114;
  assign _GEN_117 = _GEN_95 & _GEN_116;
  assign _GEN_118 = ~_GEN_95 & _GEN_116;
  assign _GEN_119 = _GEN_96 & _GEN_118;
  assign _GEN_120 =
    _GEN_119 | _GEN_117 | _GEN_115 | _GEN_113 | _GEN_111 | _GEN_109 | _GEN_107 | _GEN_105
    | _GEN_103 | _GEN_101 | _GEN_99 | _GEN_97;
  assign _GEN_121 = _GEN_118 & ~_GEN_96;
  assign _GEN_122 = _GEN_68[3:0] === 4'h0;
  assign _GEN_123 = _GEN_68[3:0] === 4'h1;
  assign _GEN_124 = _GEN_68[3:0] === 4'h2;
  assign _GEN_125 = _GEN_68[3:0] === 4'h3;
  assign _GEN_126 = _GEN_68[3:0] === 4'h4;
  assign _GEN_127 = _GEN_68[3:0] === 4'h5;
  assign _GEN_128 = _GEN_68[3:0] === 4'h6;
  assign _GEN_129 = _GEN_68[3:0] === 4'h7;
  assign _GEN_130 = _GEN_68[3:0] === 4'h8;
  assign _GEN_131 = _GEN_68[3:0] === 4'h9;
  assign _GEN_132 = _GEN_68[3:0] === 4'hA;
  assign _GEN_133 = _GEN_68[3:0] === 4'hB;
  assign _GEN_134 = gp_bits < 5'hC;
  assign _GEN_135 = gp_bits == 5'h2;
  assign _GEN_136 = gp_bits == 5'hE;
  assign _GEN_137 = _GEN_136 & ~_GEN_134 | ~_GEN_136 & ~_GEN_134;
  assign _GEN_138 = gp_data_sync[1] & _GEN_137;
  assign _GEN_139 = _GEN_137 & ~(gp_data_sync[1]);
  assign _GEN_140 = _GEN_139 | _GEN_138;
  assign _GEN_141 = _GEN_80 & ~gp_sample_pending;
  assign _GEN_142 = _GEN_82 & _GEN_141;
  assign _GEN_143 = _GEN_83 & _GEN_142;
  assign _GEN_144 = ~_GEN_84 & _GEN_143;
  assign _GEN_145 = ~(_GEN_67[4]) & _GEN_144;
  assign _GEN_146 = ~_GEN_85 & _GEN_145;
  assign _GEN_147 = ~_GEN_86 & _GEN_146;
  assign _GEN_148 = ~_GEN_87 & _GEN_147;
  assign _GEN_149 = ~_GEN_88 & _GEN_148;
  assign _GEN_150 = ~_GEN_89 & _GEN_149;
  assign _GEN_151 = ~_GEN_90 & _GEN_150;
  assign _GEN_152 = ~_GEN_91 & _GEN_151;
  assign _GEN_153 = ~_GEN_92 & _GEN_152;
  assign _GEN_154 = ~_GEN_93 & _GEN_153;
  assign _GEN_155 = ~_GEN_94 & _GEN_154;
  assign _GEN_156 = ~_GEN_95 & _GEN_155;
  assign _GEN_157 =
    _GEN_85 & _GEN_145 | _GEN_86 & _GEN_146 | _GEN_87 & _GEN_147 | _GEN_88 & _GEN_148
    | _GEN_89 & _GEN_149 | _GEN_90 & _GEN_150 | _GEN_91 & _GEN_151 | _GEN_92 & _GEN_152
    | _GEN_93 & _GEN_153 | _GEN_94 & _GEN_154 | _GEN_95 & _GEN_155 | _GEN_96 & _GEN_156
    | ~_GEN_96 & _GEN_156 | _GEN_67[4] & _GEN_144;
  assign _GEN_158 = ~(_GEN_68[4]) & _GEN_157;
  assign _GEN_159 = ~_GEN_122 & _GEN_158;
  assign _GEN_160 = ~_GEN_123 & _GEN_159;
  assign _GEN_161 = ~_GEN_124 & _GEN_160;
  assign _GEN_162 = ~_GEN_125 & _GEN_161;
  assign _GEN_163 = ~_GEN_126 & _GEN_162;
  assign _GEN_164 = ~_GEN_127 & _GEN_163;
  assign _GEN_165 = ~_GEN_128 & _GEN_164;
  assign _GEN_166 = ~_GEN_129 & _GEN_165;
  assign _GEN_167 = ~_GEN_130 & _GEN_166;
  assign _GEN_168 = ~_GEN_131 & _GEN_167;
  assign _GEN_169 = _GEN_131 & _GEN_167;
  assign _GEN_170 = _GEN_169 | _GEN_168 & _GEN_132;
  assign _GEN_171 = _GEN_130 & _GEN_166;
  assign _GEN_172 = _GEN_129 & _GEN_165;
  assign _GEN_173 = _GEN_128 & _GEN_164;
  assign _GEN_174 = _GEN_173 | _GEN_172;
  assign _GEN_175 = _GEN_127 & _GEN_163;
  assign _GEN_176 = _GEN_126 & _GEN_162;
  assign _GEN_177 = _GEN_125 & _GEN_161;
  assign _GEN_178 = _GEN_124 & _GEN_160;
  assign _GEN_179 = _GEN_123 & _GEN_159;
  assign _GEN_180 = _GEN_122 & _GEN_158;
  assign _GEN_181 = _GEN_157 & _GEN_68[4];
  assign _GEN_182 =
    ~_GEN_181
    & (_GEN_180 | _GEN_179 | _GEN_178 | _GEN_177 | _GEN_176 | _GEN_175 | ~_GEN_173
       & ~_GEN_172 & (_GEN_171 | _GEN_169)) | ~_GEN_121 & _GEN_120;
  assign _GEN_183 = _GEN_143 & _GEN_84;
  assign _GEN_184 = _GEN_142 & ~_GEN_83;
  assign _GEN_185 = ~_GEN_80 & ~gp_sample_pending;
  assign _GEN_186 = _GEN_141 & ~_GEN_82;
  assign _GEN_187 = ~_GEN_186 & _GEN_185 & gp_clock_sync[1] & ~gp_clock_old;
  assign _GEN_188 = _GEN_186 | ~_GEN_185;
  assign _GEN_189 = gp_sample_pending & ~_GEN_81;
  assign _GEN_190 = _GEN_189 | ~_GEN_188;
  assign _GEN_191 = ~_GEN_189 & _GEN_188;
  assign _GEN_192 = _GEN_81 & gp_sample_pending;
  assign _GEN_193 = _GEN_134 & _GEN_192;
  assign _GEN_194 = _GEN_135 & _GEN_193 | ~_GEN_135 & _GEN_193;
  assign _GEN_195 = ~_GEN_134 & _GEN_192;
  assign _GEN_196 = _GEN_136 & _GEN_195 | ~_GEN_136 & _GEN_195;
  assign _GEN_197 =
    gp_data_sync[1] & _GEN_194 | ~(gp_data_sync[1]) & _GEN_194 | gp_data_sync[1]
    & _GEN_196 | ~(gp_data_sync[1]) & _GEN_196;
  assign _GEN_198 = ~_GEN_197 & ~_GEN_189 & ~_GEN_186 & ~_GEN_185;
  assign _GEN_199 = _GEN_133 & ~_GEN_132 & _GEN_168;
  assign _GEN_200 = _GEN_199 | ~(_GEN_197 | _GEN_189 | _GEN_186 | _GEN_185);
  assign _GEN_201 =
    _GEN_199 | ~_GEN_197 & ~_GEN_189 & ~_GEN_186 & ~_GEN_185 & ~_GEN_184 & ~_GEN_183
    & _GEN_182;
  assign _GEN_202 = mem_state === 5'h6;
  assign _GEN_203 = |spi_byte;
  assign _GEN_204 = mem_state === 5'hD;
  assign _GEN_205 = spi_byte == 4'h1;
  assign _GEN_206 = ~_GEN_203 & _GEN_202;
  assign _GEN_207 = _GEN_62 & _GEN_206;
  assign _GEN_208 = _GEN_204 & ~_GEN_202;
  assign _GEN_209 = _GEN_208 | _GEN_207;
  assign _GEN_210 = ~_GEN_208 & ~_GEN_207;
  assign _GEN_211 = _GEN_203 & _GEN_202;
  assign _GEN_212 = ~_GEN_205 & _GEN_60 & _GEN_211;
  assign _GEN_213 = _GEN_211 & ~_GEN_60;
  assign _GEN_214 = _GEN_206 & ~_GEN_62;
  assign _GEN_215 = ~_GEN_202 & ~_GEN_204;
  assign _GEN_216 = _GEN_215 | _GEN_214 | _GEN_213 | _GEN_212 | ~(_GEN_208 & reinit);
  assign _GEN_217 = ~_GEN_215 & ~_GEN_214 & ~_GEN_213 & ~_GEN_212 & _GEN_208 & reinit;
  assign _GEN_218 = _GEN_215 | _GEN_214 | _GEN_213 | _GEN_212;
  assign _GEN_219 = ~_GEN_215 & ~_GEN_214 & ~_GEN_213 & ~_GEN_212 & (_GEN_210 | reinit);
  assign _GEN_220 = ~_GEN_17 & mem_state != 5'h6 & mem_state != 5'hD;
  assign _GEN_221 = _GEN_69 | _GEN_13;
  assign _GEN_222 = (_GEN_13 | _GEN_15) & (|(spi_byte[3:2])) & _GEN_20 < 32'h8;
  assign _GEN_223 = _GEN_70 != 8'h31;
  assign _GEN_224 = _GEN_70 != 8'h44;
  assign _GEN_225 = _GEN_70 != 8'h54;
  assign _GEN_226 = ~_GEN_22 & _GEN_6;
  assign _GEN_227 = ~_GEN_23 & _GEN_226;
  assign _GEN_228 = ~_GEN_25 & _GEN_227;
  assign _GEN_229 = _GEN_26 & _GEN_228;
  assign _GEN_230 = _GEN_25 & _GEN_227;
  assign _GEN_231 = _GEN_22 & _GEN_6 | _GEN_23 & _GEN_226;
  assign _GEN_232 = _GEN_228 & ~_GEN_26;
  assign _GEN_233 = ~_GEN_232 & (_GEN_231 ? _GEN_225 : _GEN_230 ? _GEN_224 : _GEN_229 & _GEN_223);
  assign _GEN_234 = _GEN_70 != _GEN_24;
  assign _GEN_235 = |(spi_shift[6:3]);
  assign _GEN_236 = _GEN_70 != scene[15:8];
  assign _GEN_237 = _GEN_70 != scene[7:0];
  assign _GEN_238 = _GEN_70 != 8'h5A;
  assign _GEN_239 = ~_GEN_22 & _GEN_13;
  assign _GEN_240 = _GEN_23 & _GEN_239;
  assign _GEN_241 = ~_GEN_11 & _GEN_240;
  assign _GEN_242 = _GEN_11 & _GEN_240;
  assign _GEN_243 = ~_GEN_23 & _GEN_239;
  assign _GEN_244 = _GEN_25 & _GEN_243;
  assign _GEN_245 = ~_GEN_11 & _GEN_244;
  assign _GEN_246 = ~_GEN_25 & _GEN_243;
  assign _GEN_247 = _GEN_26 & _GEN_246;
  assign _GEN_248 = ~_GEN_11 & _GEN_247;
  assign _GEN_249 = _GEN_22 & _GEN_13;
  assign _GEN_250 = _GEN_11 & _GEN_244;
  assign _GEN_251 = _GEN_11 & _GEN_247;
  assign _GEN_252 = _GEN_246 & ~_GEN_26;
  assign _GEN_253 =
    ~_GEN_252 & (_GEN_251 | _GEN_250 | ~_GEN_249 & ~_GEN_248 & ~_GEN_245 & _GEN_242)
    | _GEN_201;
  assign _GEN_254 = _GEN_252 | _GEN_251 | _GEN_250;
  assign _GEN_255 =
    _GEN_254
      ? _GEN_233
      : _GEN_249
          ? _GEN_238 | _GEN_233
          : _GEN_248
              ? _GEN_237 | _GEN_233
              : _GEN_245
                  ? _GEN_236 | _GEN_233
                  : _GEN_242 ? _GEN_235 | _GEN_233 : _GEN_241 & _GEN_234 | _GEN_233;
  assign _GEN_256 =
    spi_byte == (status_tx
                   ? 4'h1
                   : {~((|(mem_state[4:1])) & mem_state < 5'h6 | _GEN_9 | flash_reset),
                      3'h0});
  assign _GEN_257 = mem_state === 5'h0;
  assign _GEN_258 = mem_state === 5'h1;
  assign _GEN_259 = spi_shift[6:5] == 2'h0;
  assign _GEN_260 = {spi_shift[4:0], uio_in[2]};
  assign _GEN_261 = flash_ok & good & _GEN_259 & color == _GEN_260;
  assign _GEN_262 = mem_state === 5'hE;
  assign _GEN_263 = mem_state === 5'h2;
  assign _GEN_264 = mem_state === 5'h3;
  assign _GEN_265 = mem_state === 5'hF;
  assign _GEN_266 = mem_state === 5'h4;
  assign _GEN_267 = mem_state === 5'h5;
  assign _GEN_268 = mem_state === 5'h7;
  assign _GEN_269 = mem_state === 5'h8;
  assign _GEN_270 = mem_state === 5'h9;
  assign _GEN_271 = mem_state === 5'hA;
  assign _GEN_272 = mem_state === 5'hB;
  assign _GEN_273 = mem_state === 5'hC;
  assign _GEN_274 = mem_state === 5'h10;
  assign _GEN_275 = mem_state === 5'h11;
  assign _GEN_276 = ~flash_busy & ~(spi_shift[6]);
  assign _GEN_277 = _GEN_62 & ~_GEN_72;
  assign _GEN_278 = ~_GEN_48 & _GEN_277 | _GEN_48 & _GEN_277;
  assign _GEN_279 = ~(scene[15]) & _GEN_278;
  assign _GEN_280 =
    scene[16] & _GEN_279 | ~(scene[16]) & _GEN_279 | scene[15] & _GEN_278 | ~_GEN_62
    & ~_GEN_72;
  assign _GEN_281 = ~gp_sample_pending & _GEN_280;
  assign _GEN_282 = _GEN_80 & _GEN_281;
  assign _GEN_283 = _GEN_82 & _GEN_282;
  assign _GEN_284 = _GEN_83 & _GEN_283;
  assign _GEN_285 = ~_GEN_84 & _GEN_284;
  assign _GEN_286 = ~(_GEN_67[4]) & _GEN_285;
  assign _GEN_287 = ~_GEN_85 & _GEN_286;
  assign _GEN_288 = ~_GEN_86 & _GEN_287;
  assign _GEN_289 = ~_GEN_87 & _GEN_288;
  assign _GEN_290 = ~_GEN_88 & _GEN_289;
  assign _GEN_291 = ~_GEN_89 & _GEN_290;
  assign _GEN_292 = ~_GEN_90 & _GEN_291;
  assign _GEN_293 = ~_GEN_91 & _GEN_292;
  assign _GEN_294 = ~_GEN_92 & _GEN_293;
  assign _GEN_295 = ~_GEN_93 & _GEN_294;
  assign _GEN_296 = ~_GEN_94 & _GEN_295;
  assign _GEN_297 = ~_GEN_95 & _GEN_296;
  assign _GEN_298 =
    _GEN_85 & _GEN_286 | _GEN_86 & _GEN_287 | _GEN_87 & _GEN_288 | _GEN_88 & _GEN_289
    | _GEN_89 & _GEN_290 | _GEN_90 & _GEN_291 | _GEN_91 & _GEN_292 | _GEN_92 & _GEN_293
    | _GEN_93 & _GEN_294 | _GEN_94 & _GEN_295 | _GEN_95 & _GEN_296 | _GEN_96 & _GEN_297
    | ~_GEN_96 & _GEN_297 | _GEN_67[4] & _GEN_285;
  assign _GEN_299 = ~(_GEN_68[4]) & _GEN_298;
  assign _GEN_300 = ~_GEN_122 & _GEN_299;
  assign _GEN_301 = ~_GEN_123 & _GEN_300;
  assign _GEN_302 = ~_GEN_124 & _GEN_301;
  assign _GEN_303 = ~_GEN_125 & _GEN_302;
  assign _GEN_304 = ~_GEN_126 & _GEN_303;
  assign _GEN_305 = ~_GEN_127 & _GEN_304;
  assign _GEN_306 = ~_GEN_128 & _GEN_305;
  assign _GEN_307 = ~_GEN_129 & _GEN_306;
  assign _GEN_308 = ~_GEN_130 & _GEN_307;
  assign _GEN_309 = ~_GEN_131 & _GEN_308;
  assign _GEN_310 = ~_GEN_132 & _GEN_309;
  assign _GEN_311 = gp_sample_pending & _GEN_280;
  assign _GEN_312 = _GEN_81 & _GEN_311;
  assign _GEN_313 = _GEN_134 & _GEN_312;
  assign _GEN_314 = _GEN_135 & _GEN_313 | ~_GEN_135 & _GEN_313;
  assign _GEN_315 = ~_GEN_134 & _GEN_312;
  assign _GEN_316 = _GEN_136 & _GEN_315 | ~_GEN_136 & _GEN_315;
  assign _GEN_317 =
    ~_GEN_133 & _GEN_310 | _GEN_132 & _GEN_309 | _GEN_131 & _GEN_308 | _GEN_130 & _GEN_307
    | _GEN_129 & _GEN_306 | _GEN_128 & _GEN_305 | _GEN_127 & _GEN_304 | _GEN_126
    & _GEN_303 | _GEN_125 & _GEN_302 | _GEN_124 & _GEN_301 | _GEN_123 & _GEN_300
    | _GEN_122 & _GEN_299 | _GEN_68[4] & _GEN_298 | _GEN_84 & _GEN_284 | ~_GEN_83
    & _GEN_283 | ~_GEN_80 & _GEN_281 | ~_GEN_82 & _GEN_282 | ~_GEN_81 & _GEN_311
    | gp_data_sync[1] & _GEN_314 | ~(gp_data_sync[1]) & _GEN_314 | gp_data_sync[1]
    & _GEN_316 | ~(gp_data_sync[1]) & _GEN_316 | _GEN_133 & _GEN_310;
  assign _GEN_318 = _GEN_202 & _GEN_317;
  assign _GEN_319 = _GEN_203 & _GEN_318;
  assign _GEN_320 = _GEN_60 & _GEN_319;
  assign _GEN_321 = ~_GEN_203 & _GEN_318;
  assign _GEN_322 = ~_GEN_202 & _GEN_317;
  assign _GEN_323 =
    _GEN_205 & _GEN_320 | _GEN_62 & _GEN_321 | _GEN_204 & _GEN_322 | ~_GEN_205 & _GEN_320
    | ~_GEN_60 & _GEN_319 | ~_GEN_62 & _GEN_321 | ~_GEN_204 & _GEN_322;
  assign _GEN_324 = ~cs_wait & _GEN_323;
  assign _GEN_325 = ~_GEN_220 & _GEN_324;
  assign _GEN_326 = _GEN_17 & _GEN_325;
  assign _GEN_327 = spi_sck & _GEN_326;
  assign _GEN_328 = _GEN_222 & _GEN_327 | ~_GEN_222 & _GEN_327;
  assign _GEN_329 = ~_GEN_33 & _GEN_328;
  assign _GEN_330 = _GEN_6 & _GEN_329;
  assign _GEN_331 = ~_GEN_22 & _GEN_330;
  assign _GEN_332 = ~_GEN_23 & _GEN_331;
  assign _GEN_333 = ~_GEN_25 & _GEN_332;
  assign _GEN_334 =
    _GEN_26 & _GEN_333 | _GEN_25 & _GEN_332 | _GEN_23 & _GEN_331 | _GEN_22 & _GEN_330
    | ~_GEN_26 & _GEN_333 | ~_GEN_6 & _GEN_329;
  assign _GEN_335 = _GEN_13 & _GEN_334;
  assign _GEN_336 = ~_GEN_22 & _GEN_335;
  assign _GEN_337 = _GEN_23 & _GEN_336;
  assign _GEN_338 = ~_GEN_23 & _GEN_336;
  assign _GEN_339 = _GEN_25 & _GEN_338;
  assign _GEN_340 = ~_GEN_25 & _GEN_338;
  assign _GEN_341 = _GEN_26 & _GEN_340;
  assign _GEN_342 =
    ~_GEN_11 & _GEN_337 | _GEN_11 & _GEN_337 | ~_GEN_11 & _GEN_339 | ~_GEN_11 & _GEN_341
    | _GEN_22 & _GEN_335 | _GEN_11 & _GEN_339 | _GEN_11 & _GEN_341 | ~_GEN_26 & _GEN_340
    | ~_GEN_13 & _GEN_334;
  assign _GEN_343 = _GEN_256 & _GEN_342;
  assign _GEN_344 = ~_GEN_257 & _GEN_343;
  assign _GEN_345 = _GEN_258 & _GEN_344;
  assign _GEN_346 = ~flash_reset & _GEN_345;
  assign _GEN_347 = _GEN_276 | ~_GEN_216;
  assign _GEN_348 = _GEN_276 | _GEN_217;
  assign _GEN_349 = ~_GEN_258 & _GEN_344;
  assign _GEN_350 = ~_GEN_262 & _GEN_349;
  assign _GEN_351 = ~_GEN_263 & _GEN_350;
  assign _GEN_352 = ~_GEN_264 & _GEN_351;
  assign _GEN_353 = ~_GEN_265 & _GEN_352;
  assign _GEN_354 = ~_GEN_266 & _GEN_353;
  assign _GEN_355 = ~_GEN_267 & _GEN_354;
  assign _GEN_356 = ~_GEN_268 & _GEN_355;
  assign _GEN_357 = ~_GEN_269 & _GEN_356;
  assign _GEN_358 = ~_GEN_270 & _GEN_357;
  assign _GEN_359 = ~_GEN_271 & _GEN_358;
  assign _GEN_360 = ~_GEN_272 & _GEN_359;
  assign _GEN_361 = ~_GEN_273 & _GEN_360;
  assign _GEN_362 = ~_GEN_274 & _GEN_361;
  assign _GEN_363 = _GEN_275 & _GEN_362;
  assign _GEN_364 = _GEN_362 & ~_GEN_275;
  assign _GEN_365 = _GEN_359 & _GEN_272;
  assign _GEN_366 = _GEN_357 & _GEN_270;
  assign _GEN_367 = _GEN_269 & _GEN_356;
  assign _GEN_368 = _GEN_268 & _GEN_355;
  assign _GEN_369 = _GEN_354 & _GEN_267;
  assign _GEN_370 = _GEN_353 & _GEN_266;
  assign _GEN_371 = _GEN_352 & _GEN_265;
  assign _GEN_372 = _GEN_351 & _GEN_264;
  assign _GEN_373 = _GEN_350 & _GEN_263;
  assign _GEN_374 = _GEN_349 & _GEN_262;
  assign _GEN_375 = _GEN_345 & flash_reset;
  assign _GEN_376 = _GEN_257 & _GEN_343;
  assign _GEN_377 = _GEN_376 & flash_reset;
  assign _GEN_378 =
    _GEN_377 | _GEN_375 | _GEN_374 | _GEN_373 | _GEN_372 | _GEN_371 | _GEN_370 | _GEN_369;
  assign _GEN_379 =
    _GEN_377 | _GEN_375 | _GEN_374 | _GEN_373 | _GEN_372 | _GEN_371 | _GEN_370 | _GEN_369
    | _GEN_368 | _GEN_367 | _GEN_366 | _GEN_365 | _GEN_364 | _GEN_363 | _GEN_346;
  assign _GEN_380 =
    ~_GEN_377 & ~_GEN_375 & ~_GEN_374 & ~_GEN_373 & ~_GEN_372 & ~_GEN_371 & ~_GEN_370
    & ~_GEN_369 & ~_GEN_368 & ~_GEN_367 & ~_GEN_366 & ~_GEN_365 & ~_GEN_364 & ~_GEN_363
    & ~_GEN_346;
  assign _GEN_381 = _GEN_326 & ~spi_sck;
  assign _GEN_382 =
    ~_GEN_381 & ~_GEN_377 & ~_GEN_375 & ~_GEN_374 & ~_GEN_373 & ~_GEN_372 & ~_GEN_371
    & ~_GEN_370 & ~_GEN_369 & ~_GEN_368 & ~_GEN_367 & ~_GEN_366 & ~_GEN_365 & ~_GEN_364
    & ~_GEN_363 & ~_GEN_346;
  assign _GEN_383 = _GEN_220 & _GEN_324;
  assign _GEN_384 = _GEN_323 & cs_wait;
  assign _GEN_385 = ~_GEN_384 & (_GEN_383 | ~_GEN_381);
  assign _GEN_386 = _GEN_33 & _GEN_328;
  assign _GEN_387 =
    _GEN_386 | _GEN_384 | _GEN_383 | _GEN_381 | _GEN_377 | _GEN_375 | _GEN_374 | _GEN_373
    | _GEN_372 | _GEN_371 | _GEN_370 | _GEN_369 | _GEN_368 | _GEN_367 | _GEN_366
    | _GEN_365 | _GEN_364;
  assign _GEN_388 = _GEN_386 | _GEN_384 | _GEN_383 | _GEN_381;
  assign _GEN_389 = _GEN_386 | _GEN_384;
  assign _GEN_390 = ~flash_reset & _GEN_376;
  assign _GEN_391 =
    _GEN_390 | _GEN_386 | _GEN_384 | _GEN_383 | _GEN_381 | _GEN_377 | _GEN_375 | _GEN_374
    | _GEN_373 | _GEN_372 | _GEN_371 | _GEN_370 | _GEN_369 | _GEN_368 | _GEN_367
    | _GEN_366 | _GEN_365 | _GEN_364;
  assign _GEN_392 = _GEN_271 & _GEN_358;
  assign _GEN_393 = _GEN_273 & _GEN_360;
  assign _GEN_394 = _GEN_274 & _GEN_361;
  assign _GEN_395 = _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390;
  assign _GEN_396 = ~_GEN_256 & _GEN_342;
  assign _GEN_397 = _GEN_396 | _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390;
  assign _GEN_398 = _GEN_396 | _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | _GEN_386;
  assign _GEN_399 = _GEN_325 & ~_GEN_17;
  assign _GEN_400 =
    _GEN_399 | _GEN_396 | _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | _GEN_386 | _GEN_384
    | _GEN_383 | _GEN_381 | _GEN_377 | _GEN_375 | _GEN_374 | _GEN_373 | _GEN_372
    | _GEN_371 | _GEN_370 | _GEN_369 | _GEN_368 | _GEN_367 | _GEN_366 | _GEN_365
    | _GEN_364 | _GEN_363 | _GEN_346;
  assign _GEN_401 =
    ~_GEN_399 & ~_GEN_396 & ~_GEN_394 & ~_GEN_393 & ~_GEN_392 & ~_GEN_390 & ~_GEN_386
    & ~_GEN_384 & ~_GEN_383 & ~_GEN_381 & ~_GEN_377 & ~_GEN_375 & ~_GEN_374 & ~_GEN_373
    & ~_GEN_372 & ~_GEN_371 & ~_GEN_370 & ~_GEN_369 & ~_GEN_368 & ~_GEN_367 & ~_GEN_366
    & ~_GEN_365 & ~_GEN_364 & ~_GEN_363 & ~_GEN_346;
  assign _GEN_402 = _GEN_401 | _GEN_199;
  assign _GEN_403 = _GEN_399 | _GEN_396 | _GEN_394;
  assign _GEN_404 = _GEN_399 | _GEN_396 | _GEN_394 | _GEN_393 | _GEN_392;
  assign _GEN_405 =
    _GEN_399 | _GEN_396 | _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | _GEN_386 | _GEN_384
    | _GEN_383 | _GEN_381 | _GEN_377 | _GEN_375 | _GEN_374 | _GEN_373 | _GEN_372
    | _GEN_371 | _GEN_370 | _GEN_369 | _GEN_368 | _GEN_367 | _GEN_366 | _GEN_365
    | _GEN_364;
  assign _GEN_406 = _GEN_399 | _GEN_396;
  assign _GEN_407 = gp_second[4] & gp_data_sync[1];
  assign _GEN_408 = _GEN_136 ? gp_data_sync[1] : gp_second[5];
  assign _GEN_409 = _GEN_216 ? ram_ok : 2'h0;
  assign _GEN_410 = (_GEN_215 | _GEN_214 | _GEN_213 | _GEN_212 | ~_GEN_208 | ~reinit) & flash_ok;
  assign _GEN_411 = _GEN_216 ? color : 6'h38;
  assign _GEN_412 = _GEN_218 ? flash_reset : _GEN_209 & (reinit | flash_reset);
  assign _GEN_413 =
    _GEN_121
      ? scene
      : _GEN_119
          ? {scene[19:10], scene[9:8] - 2'h1, scene[7:0]}
          : _GEN_117
              ? {scene[19:8], 8'h78}
              : _GEN_115
                  ? {scene[19:13], 13'h278}
                  : _GEN_113
                      ? {scene[19:13], ~(scene[12]), scene[11:0]}
                      : _GEN_111
                          ? {scene[19:8],
                             scene[7:4] == 4'h1 ? 4'hD : scene[7:4] - 4'h1,
                             scene[3:0]}
                          : _GEN_109
                              ? {scene[19:8],
                                 scene[7:4] == 4'hD ? 4'h1 : scene[7:4] + 4'h1,
                                 scene[3:0]}
                              : _GEN_107
                                  ? {scene[19:4],
                                     scene[3:0] == 4'h1 ? 4'hE : scene[3:0] - 4'h1}
                                  : _GEN_105
                                      ? {scene[19:4],
                                         scene[3:0] == 4'hE ? 4'h1 : scene[3:0] + 4'h1}
                                      : _GEN_103
                                          ? {scene[19:10], scene[9:8] + 2'h1, scene[7:0]}
                                          : _GEN_101
                                              ? {scene[19:12], ~(scene[11]), scene[10:0]}
                                              : _GEN_99
                                                  ? {scene[19:11], 1'h0, scene[9:0]}
                                                  : _GEN_97
                                                      ? {scene[19:11], 1'h1, scene[9:0]}
                                                      : scene;
  assign _GEN_414 =
    _GEN_199
      ? {_GEN_413[19:15], scene[14:13] - 2'h1, _GEN_413[12:0]}
      : _GEN_197 | _GEN_189 | _GEN_186 | _GEN_185 | _GEN_184 | _GEN_183
          ? scene
          : _GEN_181
              ? _GEN_413
              : _GEN_180
                  ? {_GEN_413[19], ~(scene[18]), _GEN_413[17:0]}
                  : _GEN_179
                      ? {_GEN_413[19:18], ~(scene[17]), _GEN_413[16:0]}
                      : _GEN_178
                          ? {~(scene[19]), _GEN_413[18:0]}
                          : _GEN_177
                              ? {_GEN_413[19:15], scene[14:13] + 2'h1, _GEN_413[12:0]}
                              : _GEN_176
                                  ? {_GEN_413[19:17], 1'h1, _GEN_413[15:0]}
                                  : _GEN_175
                                      ? {_GEN_413[19:17], 1'h0, _GEN_413[15:0]}
                                      : _GEN_174
                                          ? _GEN_413
                                          : _GEN_171
                                              ? {_GEN_413[19:16],
                                                 ~(scene[15]),
                                                 _GEN_413[14:0]}
                                              : _GEN_169
                                                  ? {7'h19, _GEN_413[12:0]}
                                                  : _GEN_413;
  assign _GEN_415 =
    _GEN_252
      ? _GEN_414
      : _GEN_251
          ? {_GEN_414[19:8], spi_shift, uio_in[2]}
          : _GEN_250
              ? {_GEN_414[19:16], spi_shift, uio_in[2], _GEN_414[7:0]}
              : _GEN_249 | _GEN_248 | _GEN_245 | ~_GEN_242
                  ? _GEN_414
                  : {spi_shift[2:0], uio_in[2], _GEN_414[15:0]};
  assign _GEN_416 = {2'h0, scene[14:13]};
  assign _GEN_417 =
    _GEN_77
      ? phase
      : _GEN_76 ? phase - _GEN_416 - 4'h1 : _GEN_75 ? phase + _GEN_416 + 4'h1 : phase;
  assign _GEN_418 = _GEN_121 | ~_GEN_120;
  assign _GEN_419 = _GEN_418 ? mem_state : 5'h9;
  assign _GEN_420 =
    _GEN_199
      ? 5'h9
      : _GEN_197 | _GEN_189 | _GEN_186 | _GEN_185 | _GEN_184
          ? mem_state
          : _GEN_183
              ? 5'h10
              : _GEN_181
                  ? _GEN_419
                  : _GEN_180 | _GEN_179 | _GEN_178 | _GEN_177 | _GEN_176 | _GEN_175
                      ? 5'h9
                      : _GEN_174
                          ? _GEN_419
                          : _GEN_171 | _GEN_169 | ~_GEN_418 ? 5'h9 : mem_state;
  assign _GEN_421 =
    _GEN_218
      ? _GEN_420
      : _GEN_208 ? (reinit ? 5'h0 : _GEN_420) : ~_GEN_207 | reinit ? 5'h0 : 5'h7;
  assign _GEN_422 =
    _GEN_215 | _GEN_214 | _GEN_213
      ? spi_byte
      : _GEN_212 ? spi_byte - 4'h1 : _GEN_209 ? spi_byte : 4'h0;
  assign _GEN_423 =
    _GEN_232
      ? good
      : _GEN_231
          ? ~_GEN_225 & good
          : _GEN_230 ? ~_GEN_224 & good : (~_GEN_229 | ~_GEN_223) & good;
  assign _GEN_424 =
    _GEN_254
      ? _GEN_423
      : _GEN_249
          ? ~_GEN_238 & _GEN_423
          : _GEN_248
              ? ~_GEN_237 & _GEN_423
              : _GEN_245
                  ? ~_GEN_236 & _GEN_423
                  : _GEN_242 ? ~_GEN_235 & _GEN_423 : (~_GEN_241 | ~_GEN_234) & _GEN_423;
  assign _GEN_425 = spi_crc[7] ^ (_GEN_15 ? |(_GEN_32 & 8'h01) : uio_in[2]);
  assign _GEN_426 =
    _GEN_222
      ? {spi_crc[6:2], spi_crc[1] ^ _GEN_425, spi_crc[0] ^ _GEN_425, _GEN_425}
      : spi_crc;
  always @(posedge clk) begin
    reset_release <= rst_n ? {reset_release[0], 1'h1} : 2'h0;
    h <= ~_GEN_400 | _GEN_60 ? 10'h0 : _GEN_63;
    v <= _GEN_400 ? _GEN_65 : 10'h0;
    hsync <= _GEN_401 | ~(_GEN_64 > 10'h28F & _GEN_64 < 10'h2F0);
    vsync <= _GEN_401 | ~(_GEN_65 > 10'h1E9 & _GEN_65 < 10'h1EC);
    gp_latch_sync <= _GEN_400 ? {gp_latch_sync[0], ui_in[4]} : 2'h0;
    gp_clock_sync <= _GEN_400 ? {gp_clock_sync[0], ui_in[5]} : 2'h0;
    gp_data_sync <= _GEN_400 ? {gp_data_sync[0], ui_in[6]} : 2'h0;
    gp_latch_old <= _GEN_400 & gp_latch_sync[1];
    gp_clock_old <= _GEN_400 & gp_clock_sync[1];
    if (_GEN_401 | ~_GEN_199 & (_GEN_197 | _GEN_189 | _GEN_187))
      gp_sample_pending <=
        _GEN_400
        & (_GEN_199
             ? gp_sample_pending
             : ~_GEN_197 & ~_GEN_189 & (_GEN_187 | gp_sample_pending));
    if (_GEN_401 | _GEN_199 | ~_GEN_197 & ~_GEN_189 & _GEN_188 | _GEN_66)
      gp_report_pending <=
        _GEN_400 & ~_GEN_199 & (_GEN_197 | _GEN_189 | ~_GEN_186 & _GEN_185) & _GEN_80;
    if (_GEN_401 | _GEN_199 | (_GEN_197 ? ~_GEN_139 & ~_GEN_138 : _GEN_191))
      gp_first <=
        _GEN_402
          ? 6'h1F
          : _GEN_197
              ? (_GEN_140
                   ? gp_first
                   : {_GEN_135 ? gp_data_sync[1] : gp_first[5],
                      gp_first[4] & gp_data_sync[1],
                      (_GEN_135 & _GEN_134 | ~_GEN_135 & _GEN_134) & ~(gp_data_sync[1])
                        ? gp_first[3:0]
                        : 4'hB - gp_bits[3:0]})
              : _GEN_190 ? gp_first : 6'h1F;
    if (_GEN_401 | _GEN_199 | (_GEN_197 ? _GEN_140 : _GEN_191))
      gp_second <=
        _GEN_402
          ? 6'h1F
          : _GEN_197
              ? (_GEN_139
                   ? {_GEN_408, _GEN_407, gp_second[3:0]}
                   : _GEN_138 ? {_GEN_408, _GEN_407, 4'h7 - gp_bits[3:0]} : gp_second)
              : _GEN_190 ? gp_second : 6'h1F;
    if (_GEN_401 | _GEN_199 | _GEN_197 | _GEN_189 | _GEN_188)
      gp_bits <=
        _GEN_402
          ? 5'h0
          : _GEN_197 ? gp_bits + 5'h1 : _GEN_189 ? 5'h1F : _GEN_188 ? 5'h0 : gp_bits;
    if (_GEN_401 | _GEN_199 | _GEN_198 | _GEN_79)
      stale <= _GEN_400 ? (_GEN_200 ? 7'h0 : _GEN_79 ? stale + 7'h1 : stale) : 7'h7F;
    if (_GEN_401 | _GEN_199 | _GEN_198 | _GEN_78 & ~_GEN_48)
      present <= _GEN_400 & _GEN_200 ? {~(_GEN_68[4]), ~(_GEN_67[4])} : 2'h0;
    if (_GEN_403
          ? _GEN_217
          : _GEN_393 | _GEN_392
            | (_GEN_391 ? _GEN_217 : _GEN_363 ? _GEN_348 : ~_GEN_346 | _GEN_217))
      ram_ok <=
        _GEN_403
          ? _GEN_409
          : _GEN_393
              ? {_GEN_71, _GEN_409[0]}
              : _GEN_392
                  ? {_GEN_409[1], _GEN_71}
                  : _GEN_391
                      ? _GEN_409
                      : _GEN_363
                          ? (_GEN_347 ? 2'h0 : ram_ok)
                          : _GEN_346 & _GEN_216 ? ram_ok : 2'h0;
    if (_GEN_404
          ? _GEN_217
          : _GEN_390
            | (_GEN_387
                 ? _GEN_217
                 : _GEN_363 ? _GEN_348 : ~_GEN_346 | ~_GEN_261 | _GEN_217)) begin
      flash_ok <=
        _GEN_404
          ? _GEN_410
          : _GEN_390
              ? good & _GEN_259
              : _GEN_387
                  ? _GEN_410
                  : _GEN_363 ? ~_GEN_276 & _GEN_410 : _GEN_346 & _GEN_261 & _GEN_410;
      color <=
        _GEN_404
          ? _GEN_411
          : _GEN_390
              ? _GEN_260
              : _GEN_387
                  ? _GEN_411
                  : _GEN_363
                      ? (_GEN_347 ? 6'h38 : color)
                      : _GEN_346 & _GEN_261 & _GEN_216 ? color : 6'h38;
    end
    if (_GEN_405 ? _GEN_219 : _GEN_363 ? _GEN_276 | _GEN_219 : ~_GEN_346 | _GEN_219)
      flash_reset <= _GEN_405 ? _GEN_412 : _GEN_363 ? _GEN_276 | _GEN_412 : _GEN_346 & _GEN_412;
    if (~(~_GEN_399 & ~_GEN_396
          & (_GEN_394 | ~_GEN_393 & ~_GEN_392 & ~_GEN_390 & ~_GEN_386 & ~_GEN_384
             & ~_GEN_383 & _GEN_382)) | _GEN_406) begin
    end else
      flash_busy <=
        _GEN_394
          ? uio_in[2]
          : (_GEN_393 | _GEN_392 | _GEN_390 | _GEN_386 | _GEN_384 | _GEN_383 | _GEN_381
             | _GEN_377 | _GEN_375 | _GEN_374 | _GEN_373 | _GEN_372 | _GEN_371 | _GEN_370
             | _GEN_369 | _GEN_368 | _GEN_367 | _GEN_366 | _GEN_365 | _GEN_364 | _GEN_363
             | _GEN_346) & flash_busy;
    if (_GEN_401 | ~_GEN_215 & ~_GEN_214 & ~_GEN_213 & ~_GEN_212 & (_GEN_208 ? reinit : _GEN_207))
      reinit <= _GEN_401 | (_GEN_215 | _GEN_214 | _GEN_213 | _GEN_212 | _GEN_210) & reinit;
    if (_GEN_399
          ? _GEN_201
          : _GEN_397
              ? _GEN_253
              : _GEN_388
                  ? _GEN_201
                  : _GEN_378
                      ? _GEN_253
                      : _GEN_368 | _GEN_367
                          ? ~_GEN_71 | _GEN_253
                          : ~_GEN_366 & ~_GEN_365 & ~_GEN_364 & ~_GEN_363 & ~_GEN_346
                            | _GEN_253)
      scene <=
        _GEN_399
          ? _GEN_414
          : _GEN_397
              ? _GEN_415
              : _GEN_388
                  ? _GEN_414
                  : _GEN_378
                      ? _GEN_415
                      : _GEN_368
                          ? (_GEN_71 ? _GEN_415 : 20'h32278)
                          : _GEN_367
                              ? (~_GEN_71 ? 20'h32278 : _GEN_415)
                              : _GEN_366 | _GEN_365 | _GEN_364 | _GEN_363 | _GEN_346
                                  ? _GEN_415
                                  : 20'h32278;
    if (_GEN_401 | ~_GEN_199 & ~_GEN_197 & ~_GEN_189 & ~_GEN_186 & ~_GEN_185 & ~_GEN_184
        & ~_GEN_183 & ~_GEN_181 & ~_GEN_180 & ~_GEN_179 & ~_GEN_178 & ~_GEN_177
        & ~_GEN_176 & ~_GEN_175 & (_GEN_173 | _GEN_172 | ~_GEN_171 & _GEN_170) | ~_GEN_77
        & (_GEN_76 | _GEN_75))
      phase <=
        _GEN_400
          ? (_GEN_199 | _GEN_197 | _GEN_189 | _GEN_186 | _GEN_185 | _GEN_184 | _GEN_183
             | _GEN_181 | _GEN_180 | _GEN_179 | _GEN_178 | _GEN_177 | _GEN_176 | _GEN_175
               ? _GEN_417
               : _GEN_173
                   ? phase + 4'h1
                   : _GEN_172 ? phase - 4'h1 : _GEN_171 | ~_GEN_170 ? _GEN_417 : 4'h0)
          : 4'h0;
    if (~_GEN_399 & ~_GEN_396
        & (_GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | ~_GEN_386 & ~_GEN_384 & ~_GEN_383
           & ~_GEN_381) | ~_GEN_215 & ~_GEN_214 & ~_GEN_213 & ~_GEN_212
        & (~_GEN_208 | reinit) | _GEN_199 | ~_GEN_197 & ~_GEN_189 & ~_GEN_186 & ~_GEN_185
        & ~_GEN_184 & (_GEN_183 | _GEN_182))
      mem_state <=
        _GEN_406
          ? _GEN_421
          : _GEN_394
              ? 5'h11
              : _GEN_393
                  ? 5'hD
                  : _GEN_392
                      ? 5'hB
                      : _GEN_390
                          ? 5'h1
                          : _GEN_388
                              ? _GEN_421
                              : _GEN_377
                                  ? 5'h1
                                  : _GEN_375
                                      ? 5'h6
                                      : _GEN_374
                                          ? 5'h2
                                          : _GEN_373
                                              ? 5'h3
                                              : _GEN_372
                                                  ? 5'hF
                                                  : _GEN_371
                                                      ? 5'h4
                                                      : _GEN_370
                                                          ? 5'h5
                                                          : _GEN_369
                                                              ? 5'h6
                                                              : _GEN_368
                                                                  ? {4'h4, _GEN_71}
                                                                  : _GEN_367
                                                                      ? 5'h9
                                                                      : _GEN_366
                                                                          ? 5'hA
                                                                          : _GEN_365
                                                                              ? 5'hC
                                                                              : _GEN_364
                                                                                  ? 5'hD
                                                                                  : _GEN_363
                                                                                      ? (_GEN_276
                                                                                           ? 5'h0
                                                                                           : 5'hD)
                                                                                      : {1'h0,
                                                                                         _GEN_346,
                                                                                         3'h6};
    if (~_GEN_399
        & (_GEN_396 | ~_GEN_394 & ~_GEN_393 & ~_GEN_392 & ~_GEN_390 & ~_GEN_386
           & ~_GEN_384
           & (_GEN_383 | ~_GEN_381 & ~_GEN_377
              & (_GEN_375 | ~_GEN_374 & ~_GEN_373 & ~_GEN_372 & ~_GEN_371 & ~_GEN_370
                 & ~_GEN_369 & ~_GEN_368 & ~_GEN_367 & ~_GEN_366 & ~_GEN_365 & ~_GEN_364
                 & ~_GEN_363 & ~_GEN_346))) | ~_GEN_215 & ~_GEN_214 & ~_GEN_213
        & (_GEN_212 | _GEN_210))
      spi_byte <=
        _GEN_399
          ? _GEN_422
          : _GEN_396
              ? spi_byte + 4'h1
              : _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | _GEN_386 | _GEN_384
                  ? _GEN_422
                  : _GEN_383
                      ? 4'h0
                      : _GEN_381 | _GEN_377
                          ? _GEN_422
                          : _GEN_375
                              ? 4'h3
                              : _GEN_374 | _GEN_373 | _GEN_372 | _GEN_371 | _GEN_370
                                | _GEN_369 | _GEN_368 | _GEN_367 | _GEN_366 | _GEN_365
                                | _GEN_364 | _GEN_363 | _GEN_346
                                  ? _GEN_422
                                  : 4'h0;
    if (~(~_GEN_399
          & (_GEN_397
               ? _GEN_255
               : ~_GEN_386 & ~_GEN_384
                 & (_GEN_383 ? _GEN_221 : ~_GEN_381 & (_GEN_380 | _GEN_255))))
        | _GEN_399) begin
    end else
      good <=
        _GEN_397
          ? _GEN_424
          : _GEN_389
              ? good
              : _GEN_383 ? _GEN_221 | good : _GEN_381 ? good : _GEN_379 & _GEN_424;
    if (~(~_GEN_399
          & (_GEN_398
               ? _GEN_222
               : ~_GEN_384 & (_GEN_383 | ~_GEN_381 & (_GEN_380 | _GEN_222))))
        | _GEN_399) begin
    end else
      spi_crc <=
        _GEN_398
          ? _GEN_426
          : _GEN_384
              ? spi_crc
              : _GEN_383 ? 8'h0 : _GEN_381 ? spi_crc : _GEN_379 ? _GEN_426 : 8'h0;
    if (~_GEN_399 & (_GEN_396 | _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | _GEN_386 | _GEN_385))
      spi_shift <=
        _GEN_399 | _GEN_396
        | ~(_GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | _GEN_386
            | ~(_GEN_384 | _GEN_383 | _GEN_381 | ~_GEN_379))
          ? 7'h0
          : {spi_shift[5:0], uio_in[2]};
    if (~(~_GEN_399
          & (_GEN_396 | _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | _GEN_386 | ~_GEN_384))
        | _GEN_399) begin
    end else
      spi_sck <=
        ~_GEN_396 & ~_GEN_394 & ~_GEN_393 & ~_GEN_392 & ~_GEN_390 & ~_GEN_386
        & (_GEN_384 ? spi_sck : ~_GEN_383 & _GEN_381);
    if (~(~_GEN_399 & ~_GEN_396
          & (_GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | ~_GEN_386
             & (_GEN_384 | ~_GEN_383 & ~_GEN_381))) | _GEN_406) begin
    end else
      cs_wait <=
        _GEN_394 | _GEN_393 | _GEN_392 | _GEN_390
        | (_GEN_386 ? cs_wait : ~_GEN_384 & (_GEN_383 | _GEN_381 ? cs_wait : _GEN_379));
    if (~(~_GEN_399
          & (_GEN_396 | ~_GEN_394 & ~_GEN_393 & ~_GEN_392 & ~_GEN_390
             & (_GEN_386 | ~_GEN_384 & (_GEN_383 | _GEN_382)))) | _GEN_399) begin
    end else
      spi_bit <=
        _GEN_396
          ? 3'h7
          : _GEN_395
              ? spi_bit
              : _GEN_386
                  ? spi_bit - 3'h1
                  : _GEN_384
                      ? spi_bit
                      : _GEN_383
                          ? (_GEN_9 ? 3'h1 : 3'h7)
                          : _GEN_381 | _GEN_377 | _GEN_375 | _GEN_374 | _GEN_373
                            | _GEN_372 | _GEN_371 | _GEN_370 | _GEN_369 | _GEN_368
                            | _GEN_367 | _GEN_366 | _GEN_365 | _GEN_364 | _GEN_363
                            | _GEN_346
                              ? spi_bit
                              : 3'h0;
    if (~_GEN_399 & ~_GEN_396 & (_GEN_394 | _GEN_393 | _GEN_392 | _GEN_390 | ~_GEN_386 & _GEN_385))
      cs_n <=
        _GEN_406
          ? 3'h0
          : _GEN_395
              ? 3'h7
              : _GEN_389
                  ? 3'h0
                  : _GEN_383
                      ? (_GEN_69
                           ? 3'h6
                           : _GEN_8 | _GEN_16 | mem_state == 5'h3 | _GEN_10 | _GEN_14
                             | _GEN_12
                               ? 3'h5
                               : 3'h3)
                      : _GEN_381 ? 3'h0 : 3'h7;
  end  // always @(posedge)
  assign uo_out =
    ena & rst_n & reset_release[1]
      ? {hsync,
         _GEN_59[0],
         _GEN_59[2],
         _GEN_59[4],
         vsync,
         _GEN_59[1],
         _GEN_59[3],
         _GEN_59[5]}
      : 8'h0;
  assign uio_out =
    ~ena | ~rst_n | ~(reset_release[1]) | reinit
      ? 8'hC1
      : {cs_n[2:1],
         _GEN_9
           ? {_GEN_34[3:2], spi_sck, _GEN_34[1:0]}
           : {2'h3, spi_sck, 1'h0, |(_GEN_32 & 8'h01)},
         cs_n[0]};
  assign uio_oe =
    ~ena ? 8'h0 : {5'h1F, rst_n & reset_release[1] & ~reinit & _GEN_9 & _GEN_17, 2'h3};
  wire __tt_generated_unused = &{ui_in, uio_in, ena, clk, rst_n, 1'b0};

endmodule
