# Runs the PC host program (../host/t1host.py) and the board agent (../host/t1_agent.py)
# against the RTL in a simulator, with no hardware.  Usage: make
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../../src
VERILOG_SOURCES += $(SRC_DIR)/tt_um_i1sme_t1.v $(SRC_DIR)/t1_core.v $(SRC_DIR)/t1_spi.v $(PWD)/../../test/tb.v
COMPILE_ARGS += -I$(SRC_DIR)
TOPLEVEL = tb
COCOTB_TEST_MODULES = test_host
include $(shell cocotb-config --makefiles)/Makefile.sim
