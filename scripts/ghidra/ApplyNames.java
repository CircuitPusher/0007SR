//Applica i nomi di funzione da un file TSV (indirizzo<TAB>nome<TAB>fonte). Crea la funzione se manca.
//Argomento headless: percorso del TSV.
//@category RS7000
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;
import java.io.*;
import java.nio.file.*;

public class ApplyNames extends GhidraScript {
  @Override
  protected void run() throws Exception {
    String[] args = getScriptArgs();
    String path = args.length > 0 ? args[0] : askFile("TSV dei nomi", "Apri").getPath();
    int ok = 0, created = 0, failed = 0;
    for (String line : Files.readAllLines(Paths.get(path))) {
      if (line.isEmpty() || line.startsWith("#")) continue;
      String[] f = line.split("\t");
      Address a = toAddr(f[0]);
      Function fn = getFunctionAt(a);
      if (fn == null) {
        disassemble(a);
        fn = createFunction(a, null);
        if (fn != null) created++;
      }
      if (fn == null) { failed++; println("non creata: " + f[0] + " " + f[1]); continue; }
      try {
        fn.setName(f[1], SourceType.USER_DEFINED);
        if (f.length > 2 && !f[2].equals("exports")) fn.setComment("nome da " + f[2]);
        ok++;
      } catch (Exception e) {
        failed++;
        println("nome non applicato: " + f[0] + " " + f[1] + " (" + e.getMessage() + ")");
      }
    }
    println("Nomi applicati: " + ok + ", funzioni create: " + created + ", errori: " + failed);
  }
}
