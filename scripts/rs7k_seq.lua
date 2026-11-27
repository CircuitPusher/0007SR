-- Prova automatica del driver rs7000 (MAME, -autoboot_script). Sequenza nella variabile RS7K_SEQ:
--   "secondi:azione,secondi:azione,..."  azione = nome di un tasto del pannello (PORT_NAME: LOAD, F1, PLAY...),
--   "snap" (schermata in -snapshot_directory), "exit", "dma" (registri del DMAC), "E<n><+|-><scatti>" (encoder
--   Knob n+1, es. E1+2), "S<n>" (selettore MASTER EFFECT in posizione n, 0-7: 6 = LO-FI). PCS0/PCS1: intervallo in secondi in cui campionare PC/PR della CPU (i 25 piu' frequenti).
-- Esempio (carica il primo file ALL della SmartMedia):
--   RS7K_SEQ="20:LOAD,22:E1+1,23:F4,25:F4,26:F3,55:snap,56:exit" ./rs7k rs7000 -rompath roms -video none \
--     -sound none -nothrottle -autoboot_script ../scripts/rs7k_seq.lua -snapshot_directory /tmp/snap
-- sequenza: {secondi, tasto o "snap"}
local seq = {}
for item in string.gmatch(os.getenv("RS7K_SEQ") or "", "[^,]+") do
  local t, k = item:match("([%d%.]+):(.+)")
  table.insert(seq, {tonumber(t), k})
end
local fields = {}
for tag, port in pairs(manager.machine.ioport.ports) do
  for name, f in pairs(port.fields) do fields[name] = f end
end
local i, held = 1, nil
local pcs = {}
local ps0, ps1 = tonumber(os.getenv("PCS0") or "-1"), tonumber(os.getenv("PCS1") or "-1") -- PCSAMPLE
emu.register_periodic(function()
  local now = manager.machine.time:as_double()
  if now >= ps0 and now < ps1 then
    local st = manager.machine.devices[":maincpu"].state
    local k = string.format("%08x pr %08x", st["PC"].value, st["PR"].value)
    pcs[k] = (pcs[k] or 0) + 1
  elseif now >= ps1 and ps1 > 0 and pcs then
    local arr = {}
    for k, v in pairs(pcs) do table.insert(arr, {k, v}) end
    table.sort(arr, function(a, b) return a[2] > b[2] end)
    for j = 1, math.min(25, #arr) do print("PCS " .. arr[j][1] .. " " .. arr[j][2]) end
    pcs = nil
  end
  if held and now >= held[2] then held[1]:clear_value(); held = nil end
  while seq[i] and now >= seq[i][1] do
    local k = seq[i][2]
    if k == "snap" then manager.machine.video:snapshot()
    elseif k == "exit" then manager.machine:exit()
    elseif k == "dma" then
      local sp = manager.machine.devices[":maincpu"].spaces["program"]
      for ch = 0, 3 do
        local b = 0x04000020 + ch * 0x10
        print(string.format("DMA%d SAR %08x DAR %08x TCR %08x CHCR %08x", ch, sp:read_u32(b), sp:read_u32(b+4), sp:read_u32(b+8), sp:read_u32(b+12)))
      end
      print(string.format("DMAOR %04x", sp:read_u16(0x04000060)))
    elseif k:match("^S%d$") then
      manager.machine.devices[":maincpu"].spaces["program"]:write_u32(0x1c000010, (4 << 24) | tonumber(k:sub(2)))
    elseif k:match("^E%d[%+%-]%d+$") then
      local n, sg, c = k:match("^E(%d)([%+%-])(%d+)$")
      local v = tonumber(c); if sg == "-" then v = -v end
      manager.machine.devices[":maincpu"].spaces["program"]:write_u32(0x1c000010, (1 << 24) | (tonumber(n) << 16) | (v & 0xffff))
    else
      local f = fields[k]
      if f then f:set_value(1); held = {f, now + 0.15} else print("tasto sconosciuto " .. k) end
    end
    i = i + 1
  end
end)
