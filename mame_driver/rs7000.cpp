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
#define VERBOSE (LOG_IO | LOG_FLASH)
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
