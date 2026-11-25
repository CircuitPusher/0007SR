//Versione headless di ExportAddrs: pseudo-C (e a scelta assembly) per indirizzi o nomi.
//Argomenti: <file di uscita> <asm: si|no> <indirizzo o nome>... (crea la funzione se all'indirizzo non c'e')
//@category RS7000
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.util.*;

public class Decomp extends GhidraScript {
  private Function lookup(String s) throws Exception {
    // prima per nome, poi per indirizzo (accetta 0x, FUN_, thunk_FUN_)
    List<Function> byName = getGlobalFunctions(s);
    if (!byName.isEmpty()) return byName.get(0);
    if (s.startsWith("@")) {
      // @indirizzo = funzione che contiene l'indirizzo, o quella prima (per i literal pool); non crea nulla
      Address a = toAddr(s.substring(1).replaceFirst("^0x", ""));
      Function fn = getFunctionContaining(a);
      return fn != null ? fn : getFunctionBefore(a);
    }
    String h = s.replaceFirst("^(thunk_)?(0x|FUN_)", "");
    if (!h.matches("[0-9a-fA-F]+")) return null;
    Address a = toAddr(h);
    Function fn = getFunctionContaining(a);
    if (fn == null) {
      disassemble(a);
      fn = createFunction(a, null);
    }
    return fn;
  }

  @Override
  protected void run() throws Exception {
    String[] args = getScriptArgs();
    if (args.length < 3) { printerr("uso: <out> <si|no> <indirizzi/nomi...>"); return; }
    File out = new File(args[0]);
    boolean asm = args[1].equalsIgnoreCase("si") || args[1].equalsIgnoreCase("yes");
    DecompInterface ifc = new DecompInterface();
    ifc.openProgram(currentProgram);
    Listing listing = currentProgram.getListing();
    try (PrintWriter w = new PrintWriter(out)) {
      for (int i = 2; i < args.length; i++) {
        String s = args[i];
        Function fn = lookup(s);
        if (fn == null) { w.println("// ==== " + s + ": funzione non trovata o non creata\n"); continue; }
        w.println("// ==== " + fn.getName() + " @ " + fn.getEntryPoint() + " (" + fn.getBody().getNumAddresses() + " byte)");
        StringBuilder callers = new StringBuilder();
        for (Function c : fn.getCallingFunctions(monitor)) callers.append(c.getName()).append(' ');
        w.println("// chiamata da: " + (callers.length() > 0 ? callers.toString().trim() : "(nessun riferimento diretto)"));
        DecompileResults r = ifc.decompileFunction(fn, 120, monitor);
        w.println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// decompilazione fallita");
        if (asm) {
          w.println("/* assembly");
          InstructionIterator it = listing.getInstructions(fn.getBody(), true);
          while (it.hasNext()) { Instruction ins = it.next(); w.println(ins.getAddress() + "  " + ins); }
          w.println("*/\n");
        }
      }
    }
    ifc.dispose();
    println("Scritto " + out);
  }
}
