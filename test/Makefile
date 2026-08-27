SRC = ../src/project.v
D = -DRTL_SIM
IVERILOG_FLAGS =
IVERILOG_WARNING_FLAGS = -Wall
SDF_PRECHECK = true
EXPECTED_CHECKS = 1648
ifeq ($(GATES),yes)
EXPECTED_CHECKS = 126
# Match the pinned TinyTapeout gate-level invocation.  The untouched PDK model
# intentionally leaves physical-only tap-well pins open in the powered netlist;
# Icarus reports those only when its optional -Wall diagnostics are enabled.
IVERILOG_WARNING_FLAGS =
SKY130_MODEL_SOURCE = $(PDK_ROOT)/sky130A/libs.ref/sky130_fd_sc_hd/verilog/sky130_fd_sc_hd.v
ifeq ($(origin SRC),file)
SRC = $(PDK_ROOT)/sky130A/libs.ref/sky130_fd_sc_hd/verilog/primitives.v \
      $(SKY130_MODEL_SOURCE) gate_level_netlist.v
endif
ifneq ($(words $(filter $(SKY130_MODEL_SOURCE),$(SRC))),1)
$(error gate simulation requires exactly one upstream Sky130 model input)
endif
ifneq ($(strip $(SDF)),)
D = -DGL_TEST -DSDF_ANNOTATE -DSDF_FILE=\"$(abspath $(SDF))\" -DUSE_POWER_PINS -DSIM
IVERILOG_FLAGS = -gspecify -ginterconnect -Ttyp
SDF_PRECHECK = test -s "$(SDF)"
else
D = -DGL_TEST -DFUNCTIONAL -DUSE_POWER_PINS -DSIM -DUNIT_DELAY=\#1
endif
endif
define run_clean
	@output="$$( $(1) 2>&1 )"; status=$$?; printf '%s\n' "$$output"; \
	[ $$status -eq 0 ] || exit $$status; \
	! printf '%s\n' "$$output" | grep -Eiq '(^|[^[:alnum:]_])(warnings?|errors?|fatal)([^[:alnum:]_]|$$)'
endef
.PHONY: all clean
all:
	rm -f simv results.xml tb.vcd tb.fst
	$(SDF_PRECHECK)
	$(call run_clean,iverilog -g2012 $(IVERILOG_WARNING_FLAGS) $(IVERILOG_FLAGS) $(D) -s tb -o simv $(SRC) tb.v)
	$(call run_clean,vvp simv)
	test -s results.xml
	python3 -c 'import sys, xml.etree.ElementTree as ET; root=ET.parse("results.xml").getroot(); suites=root.findall("testsuite"); cases=suites[0].findall("testcase") if len(suites)==1 else []; sys.exit(0 if len(root)==1 and len(suites)==1 and len(suites[0])==1 and len(cases)==1 and cases[0].get("name")=="design-specific regression" and len(cases[0])==0 and suites[0].get("name")=="RTL regression" and suites[0].get("tests")=="1" and suites[0].get("failures") in (None,"0") and suites[0].get("checks")=="$(EXPECTED_CHECKS)" else 1)'
clean:
	rm -f simv results.xml tb.vcd tb.fst
