// license:BSD-3-Clause
// copyright-holders:RS7000 project
/*
    Yamaha RS7000 (2000) - groove sequencer / sampler

    Driver for personal study, modelled on ympsr2000.cpp (same chip family).
    Hardware (service manual parts list + firmware, see SPEC 5d and EMULAZIONE.md in the project):
      IC004  HD6417709F80B  SH7709 (SH-3) at 80 MHz, big-endian (Pphi = 20 MHz)
      IC037  MBM29F160      flash "PROGRAM 1": kernel (0x00000-0x1FFFF, never in an OS update) + OS block A
      IC079  MBM29F160      flash "PROGRAM 2": OS block B (run in place)
      IC093  MBM29F160      style ROM (preset phrases), not dumped
      IC023  HY57V653220B   8 MB SDRAM
      IC034  M5M51008       128 KB battery-backed SRAM
      IC054  SED1335F0B     LCD controller, 240x64 panel
      IC059  SWP30B         AWM2 tone generator + effects (wave ROMs IC065/IC068, not dumped)
      IC051  SPC7214F0B     SCSI controller

    Chip selects (physical addresses; the firmware uses P2 0xA... / 0xB... for I/O, P1 0x8... for memory):
      /CS0  0x00000000  flash (IC037, IC079, IC093 at 0x400000)
      /CS3  0x0C000000  SDRAM
      /CS4  0x10000000  SCSI DMA window
      /CS5  0x14000000  8 x 256 KB: SWP30B, second ASIC window, LCDC, SCSI, LED-S, LED-D, SW-S, SCSI PDMA
      /CS6  0x18000000  8 x 256 KB: SRAM, aux latch, SmartMedia data/ctrl, SW-IN, AIEB, -, -
    (slot assignment from github.com/JaredCabot/yamaha-rs7000, reference/08-hardware.md, CC BY 4.0)

    Status: skeleton. No kernel (the OS calls a uITRON 3.0 kernel via trapa #31, to be emulated),
    no sound, no panel. Unknown accesses are logged (run with -log, see error.log).
*/

#include "emu.h"

#include "cpu/sh/sh4.h"
#include "machine/nvram.h"
#include "video/sed1330.h"

#include "emupal.h"
#include "screen.h"
#include "speaker.h"

#define LOG_IO    (1U << 1)   // accesses to the not-yet-emulated windows
#define LOG_FLASH (1U << 2)   // writes to the flash
#define LOG_KERN  (1U << 3)   // kernel replacement: boot, trapa #31, exceptions, interrupts
#define VERBOSE (LOG_IO | LOG_FLASH | LOG_KERN)
#include "logmacro.h"


namespace {

class rs7000_state : public driver_device
{
public:
	rs7000_state(const machine_config &mconfig, device_type type, const char *tag)
		: driver_device(mconfig, type, tag)
		, m_maincpu(*this, "maincpu")
		, m_lcdc(*this, "lcdc")
	{ }

	void rs7000(machine_config &config) ATTR_COLD;

private:
	required_device<sh7709_device> m_maincpu;
	required_device<sed1330_device> m_lcdc;

	void map(address_map &map) ATTR_COLD;
	void lcdc_map(address_map &map) ATTR_COLD;
	void palette_init(palette_device &palette) ATTR_COLD;
	void machine_start() override ATTR_COLD;
	void machine_reset() override ATTR_COLD;

	// SH7709 A/D converter (only a register stub in MAME): conversions end at once, values at mid-scale.
	// Panel sliders/knobs go through it (and an analog multiplexer); real inputs to be added.
	u8 m_adcsr = 0, m_adcr = 0;
	u8 ad_data_r(offs_t offset) { return (offset & 2) ? 0x00 : 0x80; }   // ADDRxH = 0x80, ADDRxL = 0x00
	u8 ad_ctrl_r(offs_t offset) { return offset ? m_adcr : (m_adcsr | 0x80); }   // ADF = 1: conversion done
	void ad_ctrl_w(offs_t offset, u8 data) { if (offset) m_adcr = data; else m_adcsr = data & 0x7f; }

	// Kernel replacement. The real kernel (flash 0x00000-0x1FFFF) is not available: at reset we do what it would
	// have done before starting the OS (copy block A to RAM, set up registers) and install exception stubs
	// that report to the driver through a "magic" port in the unused area 7.
	static constexpr u32 KERN_VBR   = 0x8c000000;  // kernel RAM 0x8C000000-0x8C00FFFF, unused by the OS
	static constexpr u32 KERN_STACK = 0x8c00f000;  // stack for main (the kernel's initial task)
	static constexpr u32 OS_ENTRY   = 0x8c010040;  // main
	static constexpr u32 MAGIC      = 0x1c000000;  // area 7, never used by the RS7000
	void magic_w(offs_t offset, u32 data);
	void kernel_svc();
	void kernel_stop(const char *why);
	static const char *svc_name(s32 code);

	// /CS5 and /CS6 slots that are not emulated yet: log every access
	template <int Slot> u16 cs5_r(offs_t offset, u16 mem_mask);
	template <int Slot> void cs5_w(offs_t offset, u16 data, u16 mem_mask);
	template <int Slot> u8 cs6_r(offs_t offset);
	template <int Slot> void cs6_w(offs_t offset, u8 data);
	u16 cs4_r(offs_t offset, u16 mem_mask);
	void cs4_w(offs_t offset, u16 data, u16 mem_mask);
	void flash_w(offs_t offset, u16 data, u16 mem_mask);

	// LCDC: 16-bit accesses, controller on the low byte lane (status/data at +0, command/data read at +2)
	u16 lcd_r(offs_t offset);
	void lcd_w(offs_t offset, u16 data);

	static const char *const cs5_names[8];
	static const char *const cs6_names[8];
};

const char *const rs7000_state::cs5_names[8] = {
	"SWP30B", "ASIC2", "LCDC", "SCSI", "LED-S", "LED-D", "SW-S", "SCSI-PDMA" };
const char *const rs7000_state::cs6_names[8] = {
	"SRAM", "AUX", "SM-DATA", "SM-CTRL", "SW-IN", "AIEB", "CS6-6", "CS6-7" };

template <int Slot>
u16 rs7000_state::cs5_r(offs_t offset, u16 mem_mask)
{
	if (!machine().side_effects_disabled())
		LOGMASKED(LOG_IO, "%08x: read  %-9s %08x & %04x\n", m_maincpu->pc(), cs5_names[Slot], 0x14000000 + Slot * 0x40000 + offset * 2, mem_mask);
	return 0;
}

template <int Slot>
void rs7000_state::cs5_w(offs_t offset, u16 data, u16 mem_mask)
{
	LOGMASKED(LOG_IO, "%08x: write %-9s %08x = %04x & %04x\n", m_maincpu->pc(), cs5_names[Slot], 0x14000000 + Slot * 0x40000 + offset * 2, data, mem_mask);
}

template <int Slot>
u8 rs7000_state::cs6_r(offs_t offset)
{
	// SW-IN (switch columns) reads 0xff = no key pressed (polarity still to be checked)
	u8 data = (Slot == 4) ? 0xff : 0x00;
	if (!machine().side_effects_disabled())
		LOGMASKED(LOG_IO, "%08x: read  %-9s %08x -> %02x\n", m_maincpu->pc(), cs6_names[Slot], 0x18000000 + Slot * 0x40000 + offset, data);
	return data;
}

template <int Slot>
void rs7000_state::cs6_w(offs_t offset, u8 data)
{
	LOGMASKED(LOG_IO, "%08x: write %-9s %08x = %02x\n", m_maincpu->pc(), cs6_names[Slot], 0x18000000 + Slot * 0x40000 + offset, data);
}

u16 rs7000_state::cs4_r(offs_t offset, u16 mem_mask)
{
	if (!machine().side_effects_disabled())
		LOGMASKED(LOG_IO, "%08x: read  SCSI-DMA  %08x & %04x\n", m_maincpu->pc(), 0x10000000 + offset * 2, mem_mask);
	return 0;
}

void rs7000_state::cs4_w(offs_t offset, u16 data, u16 mem_mask)
{
	LOGMASKED(LOG_IO, "%08x: write SCSI-DMA  %08x = %04x & %04x\n", m_maincpu->pc(), 0x10000000 + offset * 2, data, mem_mask);
}

void rs7000_state::flash_w(offs_t offset, u16 data, u16 mem_mask)
{
	// the OS update is not in the image; anything here is a flash command we do not handle yet
	LOGMASKED(LOG_FLASH, "%08x: write FLASH     %08x = %04x & %04x\n", m_maincpu->pc(), offset * 2, data, mem_mask);
}

// uITRON 3.0 service codes used by the OS (r0 of trapa #31); names from yamaha-rs7000 reference/02-os-architecture.md
const char *rs7000_state::svc_name(s32 code)
{
	switch (code)
	{
	case -7:   return "unl_cpu";
	case -8:   return "loc_cpu";
	case -14:  return "ref_cfg";
	case -17:  return "cre_tsk";
	case -20:  return "ref_tsk";
	case -22:  return "ext_tsk";
	case -23:  return "sta_tsk";
	case -24:  return "get_tid";
	case -27:  return "chg_pri";
	case -28:  return "rot_rdq";
	case -33:  return "sus_tsk";
	case -35:  return "rsm_tsk";
	case -37:  return "tslp_tsk";   // by uITRON 3.0 numbering (slp_tsk + 1); seen with r4 = 3 (ms) in SCSI polling
	case -53:  return "wai_sem";    // by numbering; called from the wai_sem wrapper 8c015cf0
	case -38:  return "slp_tsk";
	case -39:  return "wup_tsk";
	case -41:  return "cre_flg";
	case -44:  return "ref_flg";
	case -46:  return "wai_flg";
	case -48:  return "set_flg";
	case -49:  return "cre_sem";
	case -52:  return "ref_sem";
	case -55:  return "sig_sem";
	case -65:  return "def_int";
	case -84:  return "get_tim";
	case -85:  return "dly_tsk";
	case 0x74: return "ref_mpl";
	case 0x77: return "cre_mpl";
	default:   return "?";
	}
}

void rs7000_state::machine_start()
{
	// replace MAME's A/D register stubs (0x04000080-0x04000093)
	address_space &space = m_maincpu->space(AS_PROGRAM);
	space.install_read_handler(0x04000080, 0x0400008f, emu::rw_delegate(*this, FUNC(rs7000_state::ad_data_r)));
	space.install_readwrite_handler(0x04000090, 0x04000093,
			emu::rw_delegate(*this, FUNC(rs7000_state::ad_ctrl_r)), emu::rw_delegate(*this, FUNC(rs7000_state::ad_ctrl_w)));

	save_item(NAME(m_adcsr));
	save_item(NAME(m_adcr));
}

void rs7000_state::machine_reset()
{
	address_space &space = m_maincpu->space(AS_PROGRAM);

	// block A: flash 0x020000-0x1FFFFF -> SDRAM 0x0C010000 (runs at 0x8C010000)
	for (u32 a = 0x020000; a < 0x200000; a += 4)
		space.write_dword(0x0c010000 + a - 0x020000, space.read_dword(a));

	// boot code the kernel leaves for main (0 = normal start; 1 Test Program, 2 Factory Set, 0x0100-0x0A00 Auto-Load)
	space.write_word(0x0c01003e, 0x0000);

	// exception stubs: general exceptions (VBR+0x100, trapa included) and interrupts (VBR+0x600).
	// Each one: mov.l @(lit,pc),r0 ; mov.l r0,@r0 ; rte ; nop ; .long magic+n  (r0 is bank 1 here)
	auto stub = [&space](u32 at, u32 magic)
	{
		u32 p = at & 0x1fffffff;
		space.write_word(p + 0, 0xd001);   // mov.l @(4,pc),r0  -> literal at at+8
		space.write_word(p + 2, 0x2002);   // mov.l r0,@r0
		space.write_word(p + 4, 0x002b);   // rte
		space.write_word(p + 6, 0x0009);   // nop (delay slot)
		space.write_dword(p + 8, magic);
	};
	stub(KERN_VBR + 0x100, 0xa0000000 | (MAGIC + 0));
	stub(KERN_VBR + 0x400, 0xa0000000 | (MAGIC + 4));   // TLB miss (MMU is off: should never happen)
	stub(KERN_VBR + 0x600, 0xa0000000 | (MAGIC + 8));

	m_maincpu->set_state_int(SH4_VBR, KERN_VBR);
	m_maincpu->set_state_int(SH4_R15, KERN_STACK);
	m_maincpu->set_state_int(SH_SR, 0x400000f0);   // privileged, register bank 0, interrupts masked (I=15)
	m_maincpu->set_state_int(SH4_PC, OS_ENTRY);
	LOGMASKED(LOG_KERN, "kernel: block A copied, start at %08x, VBR %08x, SP %08x\n", OS_ENTRY, KERN_VBR, KERN_STACK);
}

void rs7000_state::kernel_stop(const char *why)
{
	LOGMASKED(LOG_KERN, "kernel: STOP (%s) at %08x, SR %08x\n", why,
			u32(m_maincpu->state_int(SH4_SPC)), u32(m_maincpu->state_int(SH4_SSR)));
	m_maincpu->suspend(SUSPEND_REASON_DISABLE, true);
}

void rs7000_state::magic_w(offs_t offset, u32 data)
{
	address_space &space = m_maincpu->space(AS_PROGRAM);
	switch (offset)
	{
	case 0: // general exception
	{
		u32 expevt = space.read_dword(0xffffffd4);
		if (expevt == 0x160)
			kernel_svc();
		else
		{
			LOGMASKED(LOG_KERN, "kernel: exception EXPEVT %03x\n", expevt);
			kernel_stop("exception");
		}
		break;
	}
	case 1:
		kernel_stop("TLB miss");
		break;
	case 2: // interrupt
		LOGMASKED(LOG_KERN, "kernel: interrupt INTEVT %03x INTEVT2 %03x\n", space.read_dword(0xffffffd8), space.read_dword(0x04000000));
		kernel_stop("interrupt, not handled yet");
		break;
	}
}

// trapa #31: service code in r0, parameters in r4-r7 (bank 0, the caller's registers), error code back in r0
void rs7000_state::kernel_svc()
{
	u32 tra = m_maincpu->space(AS_PROGRAM).read_dword(0xffffffd0);
	s32 code = s32(m_maincpu->state_int(SH4_R0_BK0));
	if (code < -128 || code > 127)   // cre_mpl is loaded with mov.w (0xff77): keep the low byte, 0x77
		code = u8(code);
	u32 r4 = m_maincpu->state_int(SH4_R4_BK0);
	u32 r5 = m_maincpu->state_int(SH4_R5_BK0);
	u32 r6 = m_maincpu->state_int(SH4_R6_BK0);
	u32 r7 = m_maincpu->state_int(SH4_R7_BK0);
	u32 pc = m_maincpu->state_int(SH4_SPC);

	LOGMASKED(LOG_KERN, "trapa #%02x %4d %-8s r4=%08x r5=%08x r6=%08x r7=%08x  from %08x\n",
			tra >> 2, code, svc_name(code), r4, r5, r6, r7, pc);

	if (code == -22) // ext_tsk: main ends
	{
		kernel_stop("ext_tsk");
		return;
	}
	m_maincpu->set_state_int(SH4_R0_BK0, 0);   // E_OK (not implemented yet: every call "succeeds")
}

u16 rs7000_state::lcd_r(offs_t offset)
{
	u8 v = offset ? m_lcdc->data_r() : m_lcdc->status_r();
	return v;
}

void rs7000_state::lcd_w(offs_t offset, u16 data)
{
	if (offset)
		m_lcdc->command_w(data & 0xff);
	else
		m_lcdc->data_w(data & 0xff);
}

void rs7000_state::map(address_map &map)
{
	// /CS0: flash. IC037 (kernel area + block A), IC079 (block B), IC093 (style ROM, not dumped)
	map(0x00000000, 0x005fffff).rom().region("flash", 0).w(FUNC(rs7000_state::flash_w));

	// /CS3: 8 MB SDRAM
	map(0x0c000000, 0x0c7fffff).ram().share("sdram");

	// /CS4: SCSI DMA window
	map(0x10000000, 0x1003ffff).rw(FUNC(rs7000_state::cs4_r), FUNC(rs7000_state::cs4_w));

	// /CS5: eight 256 KB slots, 16-bit
	map(0x14000000, 0x1403ffff).rw(FUNC(rs7000_state::cs5_r<0>), FUNC(rs7000_state::cs5_w<0>));   // SWP30B
	map(0x14040000, 0x1407ffff).rw(FUNC(rs7000_state::cs5_r<1>), FUNC(rs7000_state::cs5_w<1>));   // wave transfer / effects
	map(0x14080000, 0x14080003).rw(FUNC(rs7000_state::lcd_r), FUNC(rs7000_state::lcd_w));         // SED1335
	map(0x140c0000, 0x140fffff).rw(FUNC(rs7000_state::cs5_r<3>), FUNC(rs7000_state::cs5_w<3>));   // SCSI
	map(0x14100000, 0x1413ffff).rw(FUNC(rs7000_state::cs5_r<4>), FUNC(rs7000_state::cs5_w<4>));   // LED segments
	map(0x14140000, 0x1417ffff).rw(FUNC(rs7000_state::cs5_r<5>), FUNC(rs7000_state::cs5_w<5>));   // LED digits/rows
	map(0x14180000, 0x141bffff).rw(FUNC(rs7000_state::cs5_r<6>), FUNC(rs7000_state::cs5_w<6>));   // switch rows
	map(0x141c0000, 0x141fffff).rw(FUNC(rs7000_state::cs5_r<7>), FUNC(rs7000_state::cs5_w<7>));   // SCSI PDMA

	// /CS6: eight 256 KB slots, 8-bit
	map(0x18000000, 0x1801ffff).ram().share("nvram");                                               // battery SRAM
	map(0x18040000, 0x1807ffff).rw(FUNC(rs7000_state::cs6_r<1>), FUNC(rs7000_state::cs6_w<1>));
	map(0x18080000, 0x180bffff).rw(FUNC(rs7000_state::cs6_r<2>), FUNC(rs7000_state::cs6_w<2>));    // SmartMedia data
	map(0x180c0000, 0x180fffff).rw(FUNC(rs7000_state::cs6_r<3>), FUNC(rs7000_state::cs6_w<3>));    // SmartMedia control
	map(0x18100000, 0x1813ffff).rw(FUNC(rs7000_state::cs6_r<4>), FUNC(rs7000_state::cs6_w<4>));    // switch columns
	map(0x18140000, 0x1817ffff).rw(FUNC(rs7000_state::cs6_r<5>), FUNC(rs7000_state::cs6_w<5>));    // AIEB expansion
	map(0x18180000, 0x181bffff).rw(FUNC(rs7000_state::cs6_r<6>), FUNC(rs7000_state::cs6_w<6>));
	map(0x181c0000, 0x181fffff).rw(FUNC(rs7000_state::cs6_r<7>), FUNC(rs7000_state::cs6_w<7>));

	// area 7: not used by the RS7000; port for the kernel replacement's exception stubs
	map(MAGIC, MAGIC + 0xf).w(FUNC(rs7000_state::magic_w));
}

void rs7000_state::lcdc_map(address_map &map)
{
	// display RAM: graphics 0x0000, text 0x0A00, CG RAM 0xF000 (reference/08-hardware.md 4.3)
	map(0x0000, 0xffff).ram();
}

void rs7000_state::palette_init(palette_device &palette)
{
	// colours are a guess, to be matched to a photo of the panel
	palette.set_pen_color(0, rgb_t(0xb4, 0xd2, 0x5a));
	palette.set_pen_color(1, rgb_t(0x1e, 0x28, 0x14));
}

void rs7000_state::rs7000(machine_config &config)
{
	SH7709(config, m_maincpu, 20_MHz_XTAL * 4, ENDIANNESS_BIG);
	m_maincpu->set_addrmap(AS_PROGRAM, &rs7000_state::map);

	NVRAM(config, "nvram", nvram_device::DEFAULT_ALL_0);

	PALETTE(config, "palette", FUNC(rs7000_state::palette_init), 2);

	auto &screen = SCREEN(config, "screen").set_lcd();
	screen.set_refresh_hz(60);
	screen.set_screen_update(m_lcdc, FUNC(sed1330_device::screen_update));
	screen.set_size(240, 64);
	screen.set_visarea(0, 240 - 1, 0, 64 - 1);
	screen.set_palette("palette");

	SED1330(config, m_lcdc, 8'000'000);   // clock to be checked in the schematic
	m_lcdc->set_screen("screen");
	m_lcdc->set_addrmap(0, &rs7000_state::lcdc_map);

	SPEAKER(config, "speaker", 2).front();
}

static INPUT_PORTS_START( rs7000 )
INPUT_PORTS_END

// Flash images rebuilt from the OS 1.22 update file 0532OS_.PGM by scripts/pgm2mame.py
// (16-bit words, little-endian as a programmer would read them). The kernel area is 0xff:
// a real dump of IC037 would replace rs7000_os122_ic037.bin.
ROM_START( rs7000 )
	ROM_REGION64_BE( 0x600000, "flash", ROMREGION_ERASEFF )
	ROM_LOAD16_WORD_SWAP( "rs7000_os122_ic037.bin", 0x000000, 0x200000, CRC(ee3e4a6b) SHA1(55196e4a99fc65f6e49f783b590c06e5473272fc) )
	ROM_LOAD16_WORD_SWAP( "rs7000_os122_ic079.bin", 0x200000, 0x200000, CRC(a347c07e) SHA1(f372a28366851244f89e2f27563c526ebe6a801b) )
	ROM_LOAD16_WORD_SWAP( "rs7000_ic093.bin",       0x400000, 0x200000, NO_DUMP )   // style ROM

	ROM_REGION32_BE( 0x2000000, "swp30", ROMREGION_ERASE00 )
	ROM_LOAD32_WORD_SWAP( "rs7000_ic065.bin", 0, 0x800000, NO_DUMP )   // wave ROM L
	ROM_LOAD32_WORD_SWAP( "rs7000_ic068.bin", 2, 0x800000, NO_DUMP )   // wave ROM H
ROM_END

} // anonymous namespace

SYST( 2000, rs7000, 0, 0, rs7000, rs7000, rs7000_state, empty_init, "Yamaha", "RS7000 (OS 1.22)", MACHINE_NO_SOUND | MACHINE_NOT_WORKING )
