#include "Vtb_t1.h"
#include "verilated.h"
#include "verilated_cov.h"
int main(int argc, char** argv) {
    VerilatedContext ctx; ctx.commandArgs(argc, argv);
    ctx.fatalOnError(false);  // $stop sets gotError() without aborting
    Vtb_t1 top{&ctx};
    while (!ctx.gotFinish()) { top.eval(); if (!top.eventsPending()) break; ctx.time(top.nextTimeSlot()); }
    top.final();
    if (!ctx.gotFinish() || ctx.gotError()) return 1;
    ctx.coveragep()->write("coverage.dat");
    return 0;
}
