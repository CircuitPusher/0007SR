//Esporta pseudo-C (e a scelta assembly) delle funzioni a una lista di indirizzi.
//Se all'indirizzo non c'e' una funzione, la crea.
//@category RS7000
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import java.io.*;

public class ExportAddrs extends GhidraScript {
  @Override
  protected void run() throws Exception {
    String list = askString("Indirizzi", "Indirizzi separati da virgola o spazio (es. 8c0d3af8,8c0d3b2e)", "");
    boolean asm = askYesNo("Assembly?", "Si = aggiungi anche il listato assembly");
    File f = askFile("File di output", "Salva");
    DecompInterface ifc = new DecompInterface();
    ifc.openProgram(currentProgram);
    Listing listing = currentProgram.getListing();
    int n = 0;
    try (PrintWriter w = new PrintWriter(f)) {
      for (String s : list.split("[,\\s]+")) {
        if (s.isEmpty()) continue;
        Address a = toAddr(s.replaceFirst("^(0x|FUN_)", ""));
        Function fn = getFunctionContaining(a);
        if (fn == null) {
          disassemble(a);
          fn = createFunction(a, null);
        }
        if (fn == null) { w.println("// ==== " + s + ": funzione non creata\n"); continue; }
        n++;
        w.println("// ==== " + fn.getName() + " @ " + fn.getEntryPoint() + " (" + fn.getBody().getNumAddresses() + " byte)");
        DecompileResults r = ifc.decompileFunction(fn, 60, monitor);
        if (r.decompileCompleted()) w.println(r.getDecompiledFunction().getC());
        else w.println("// decompilazione fallita");
        if (asm) {
          w.println("/* assembly");
          InstructionIterator it = listing.getInstructions(fn.getBody(), true);
          while (it.hasNext()) {
            Instruction ins = it.next();
            w.println(ins.getAddress() + "  " + ins.toString());
          }
          w.println("*/\n");
        }
      }
    }
    ifc.dispose();
    println("Funzioni esportate: " + n + " -> " + f);
  }
}
