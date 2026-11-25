//@category RS7000
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import java.io.*;
import java.util.*;

public class ExportNamed extends GhidraScript {
  @Override
  protected void run() throws Exception {
    String rx = askString("Regex nome", "Regex sul nome funzione", "^(seq_|sqf_)");
    boolean listOnly = askYesNo("Solo elenco?", "Si = solo nomi e indirizzi, No = anche pseudo-C");
    File f = askFile("File di output", "Salva");
    DecompInterface ifc = new DecompInterface();
    ifc.openProgram(currentProgram);
    List<Function> fns = new ArrayList<>();
    FunctionIterator it = currentProgram.getFunctionManager().getFunctions(true);
    while (it.hasNext()) {
      Function fn = it.next();
      if (java.util.regex.Pattern.compile(rx).matcher(fn.getName()).find()) fns.add(fn);
    }
    try (PrintWriter w = new PrintWriter(f)) {
      for (Function fn : fns) {
        w.println("// ==== " + fn.getName() + " @ " + fn.getEntryPoint() + " (" + fn.getBody().getNumAddresses() + " byte)");
        if (listOnly) continue;
        DecompileResults r = ifc.decompileFunction(fn, 60, monitor);
        if (r.decompileCompleted()) w.println(r.getDecompiledFunction().getC());
        else w.println("// decompilazione fallita");
      }
    }
    ifc.dispose();
    println("Funzioni: " + fns.size() + " -> " + f);
  }
}
