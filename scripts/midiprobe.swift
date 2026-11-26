// Prova MIDI con CoreMIDI (macOS), per il driver rs7000 di MAME sui bus IAC.
//
//   swift scripts/midiprobe.swift list                       porte disponibili
//   swift scripts/midiprobe.swift listen "IAC Driver Bus 1" SECONDI
//        stampa i messaggi ricevuti (tempo, porta, byte) e alla fine un riassunto: clock F8 al secondo, BPM
//        stimati, note on per canale; active sensing FE e clock solo contati
//   swift scripts/midiprobe.swift send "IAC Driver Bus 2" [NOTE]
//        invia NOTE note (default 8) sul canale 1, una ogni 250 ms, durata 200 ms
//
// I nomi sono quelli di "list" (sottostringa, maiuscole indifferenti).
import CoreMIDI
import Foundation

func name(_ e: MIDIObjectRef) -> String {
    var s: Unmanaged<CFString>?
    MIDIObjectGetStringProperty(e, kMIDIPropertyDisplayName, &s)
    return (s?.takeRetainedValue() as String?) ?? "?"
}
let sources = (0..<MIDIGetNumberOfSources()).map { MIDIGetSource($0) }
let dests = (0..<MIDIGetNumberOfDestinations()).map { MIDIGetDestination($0) }
func find(_ list: [MIDIEndpointRef], _ q: String) -> MIDIEndpointRef? {
    list.first { name($0).lowercased().contains(q.lowercased()) }
}

let args = CommandLine.arguments
let cmd = args.count > 1 ? args[1] : "list"
var client = MIDIClientRef()
MIDIClientCreate("midiprobe" as CFString, nil, nil, &client)

switch cmd {
case "list":
    print("sorgenti (da ascoltare):", sources.map(name))
    print("destinazioni (a cui inviare):", dests.map(name))

case "listen":
    guard args.count > 2, let src = find(sources, args[2]) else { print("sorgente non trovata"); exit(1) }
    let secs = args.count > 3 ? Double(args[3]) ?? 10 : 10
    let t0 = Date()
    var clocks = 0, sensing = 0, starts = 0, stops = 0
    var noteOn = [Int: Int]()
    var clockTimes = [Double]()
    let lock = NSLock()
    var port = MIDIPortRef()
    MIDIInputPortCreateWithProtocol(client, "in" as CFString, ._1_0, &port) { list, _ in
        let now = Date().timeIntervalSince(t0)
        for packet in list.unsafeSequence() {
            for word in packet.words() {
                // UMP MIDI 1.0: tipo 1 = system (1 byte di stato + 2), tipo 2 = channel voice
                let type = word >> 28
                let st = UInt8((word >> 16) & 0xff), d1 = UInt8((word >> 8) & 0x7f), d2 = UInt8(word & 0x7f)
                lock.lock()
                if type == 1 {
                    switch st {
                    case 0xf8: clocks += 1; clockTimes.append(now)
                    case 0xfe: sensing += 1
                    case 0xfa, 0xfb: starts += 1; print(String(format: "%8.3f  %02X (start/continue)", now, st))
                    case 0xfc: stops += 1; print(String(format: "%8.3f  FC (stop)", now))
                    default: print(String(format: "%8.3f  %02X %02X %02X", now, st, d1, d2))
                    }
                } else if type == 2 {
                    if st & 0xf0 == 0x90 && d2 > 0 { noteOn[Int(st & 15) + 1, default: 0] += 1 }
                    print(String(format: "%8.3f  %02X %02X %02X", now, st, d1, d2))
                } else {
                    print(String(format: "%8.3f  UMP %08X", now, word))
                }
                lock.unlock()
            }
        }
    }
    MIDIPortConnectSource(port, src, nil)
    print("ascolto \(name(src)) per \(secs) s")
    RunLoop.main.run(until: Date().addingTimeInterval(secs))
    lock.lock()
    print("--- clock F8: \(clocks), active sensing FE: \(sensing), start: \(starts), stop: \(stops)")
    if clockTimes.count > 48, let a = clockTimes.first, let b = clockTimes.last {
        let rate = Double(clockTimes.count - 1) / (b - a)
        print(String(format: "--- clock %.2f/s = %.1f BPM, dal secondo %.1f al %.1f", rate, rate * 60 / 24, a, b))
        var gaps = [(Double, Double)]()
        for i in 1..<clockTimes.count where clockTimes[i] - clockTimes[i - 1] > 0.5 { gaps.append((clockTimes[i - 1], clockTimes[i])) }
        if !gaps.isEmpty { print("--- buchi nel clock:", gaps.prefix(10).map { String(format: "%.1f-%.1f", $0.0, $0.1) }) }
    }
    print("--- note on per canale:", noteOn.sorted { $0.key < $1.key })
    lock.unlock()

case "send":
    guard args.count > 2, let dst = find(dests, args[2]) else { print("destinazione non trovata"); exit(1) }
    let n = args.count > 3 ? Int(args[3]) ?? 8 : 8
    var port = MIDIPortRef()
    MIDIOutputPortCreate(client, "out" as CFString, &port)
    func send(_ bytes: [UInt8]) {
        var list = MIDIPacketList()
        let p = MIDIPacketListInit(&list)
        _ = MIDIPacketListAdd(&list, MemoryLayout<MIDIPacketList>.size, p, 0, bytes.count, bytes)
        MIDISend(port, dst, &list)
    }
    print("invio \(n) note a \(name(dst))")
    for i in 0..<n {
        let note = UInt8(60 + (i % 12))
        send([0x90, note, 100]); print(String(format: "90 %02X 64", note))
        Thread.sleep(forTimeInterval: 0.2)
        send([0x80, note, 0])
        Thread.sleep(forTimeInterval: 0.05)
    }

default:
    print("comandi: list | listen PORTA SECONDI | send PORTA [NOTE]")
}
