// license:BSD-3-Clause
// copyright-holders:RS7000 project
/*
    Yamaha RS7000 (2000) - groove sequencer / sampler

    Driver for personal study, modelled on ympsr2000.cpp (same chip family).
    Hardware (service manual parts list + firmware, see SPEC 5d and EMULAZIONE.md in the project):
      IC004  HD6417709F80B  SH7709 (SH-3) at 80 MHz, big-endian (Pphi = 20 MHz)
      IC037  MBM29F160      flash "PROGRAM 1": kernel (0x00000-0x1FFFF, never in an OS update) + OS block A
      IC079  MBM29F160      flash "PROGRAM 2": OS block B (run in place)
      IC093  MBM29F160      style ROM (preset phrases); used when a dump is present (scripts/dump2mame.py)
      IC023  HY57V653220B   8 MB SDRAM
      IC034  M5M51008       128 KB battery-backed SRAM
      IC054  SED1335F0B     LCD controller, 240x64 panel
      IC059  SWP30B         AWM2 tone generator + effects (wave ROMs IC065/IC068: dump used if present)
      IC051  SPC7214F0B     SCSI controller

    Chip selects (physical addresses; the firmware uses P2 0xA... / 0xB... for I/O, P1 0x8... for memory):
      /CS0  0x00000000  flash (IC037, IC079, IC093 at 0x400000)
      /CS3  0x0C000000  SDRAM
      /CS4  0x10000000  SCSI DMA window
      /CS5  0x14000000  8 x 256 KB: SWP30B, second ASIC window, LCDC, SCSI, LED-S, LED-D, SW-S, SCSI PDMA
      /CS6  0x18000000  8 x 256 KB: SRAM, aux latch, SmartMedia data/ctrl, SW-IN, AIEB, -, -
    (slot assignment from github.com/JaredCabot/yamaha-rs7000, reference/08-hardware.md, CC BY 4.0)

    Status: the OS runs on an own uITRON 3.0 kernel (trapa #31) in this driver. Sound from MAME's swp30.
    Style ROM and wave ROMs are not in any OS update: dumps made on a real unit with the serial console dumper
    (github.com/sneak-thief/Motif-RS7000_ROM_dumper) are converted by scripts/dump2mame.py; without them the
    preset phrases can be skipped (CONFIG) and the preset drum kits use the virtual wave ROM vrom.bin.
*/

#include "emu.h"

#include "bus/midi/midi.h"
#include "imagedev/bitbngr.h"
#include "cpu/sh/sh4.h"
#include "bus/nscsi/devices.h"
#include "machine/nandflash.h"
#include "machine/nscsi_bus.h"
#include "machine/nvram.h"
#include "sound/swp30.h"
#include "video/sed1330.h"

#include "emuopts.h"
#include "fileio.h"
#include "emupal.h"

#include <deque>
#include <list>
#include <map>
#include <unordered_map>
#include <algorithm>
#include <set>
#include "screen.h"
#include "speaker.h"

#define LOG_IO    (1U << 1)   // accesses to the not-yet-emulated windows
#define LOG_FLASH (1U << 2)   // writes to the flash
#define LOG_KERN  (1U << 3)   // kernel replacement: tasks, def_int, unknown services, stops
#define LOG_SVC   (1U << 4)   // every service call (a lot)
#define VERBOSE (LOG_FLASH)
#include "logmacro.h"

// kernel and console messages go to stdout (shown with -verbose), so the machine can run without -log:
// with -log MAME's own SH3 core logs every access to EXPEVT/TRA, i.e. every kernel entry
#define LOG_MIDI  (1U << 6)   // MIDI bytes sent on the two SCIF ports
#define LOG_WAVE  (1U << 7)   // wave memory transfers through the SWP30B
#define LOG_SMC   (1U << 8)   // SmartMedia commands and power
#define LOG_SMCA  (1U << 9)   // SmartMedia addresses
#define LOG_AIEB  (1U << 10)  // AIEB2 board: serial words sent to its chips
#define LOG_SCSI  (1U << 11)  // SCSI controller commands and their ends
#define KLOG_MASK (LOG_KERN | LOG_AIEB) // add LOG_MIDI, LOG_WAVE, LOG_SCSI, LOG_SVC (every service call) as needed
#define KLOG(mask, ...) do { if (KLOG_MASK & (mask)) osd_printf_verbose(__VA_ARGS__); } while (0)


/*
    Epson S1R72104 SCSI controller (SPC7214F0B on the RS7000 board), after the Epson technical manual MF1529-01.
    Initiator side only (the firmware's target-mode code is for SCSI Comm. with a computer, not emulated).
    Registers are bytes 0x00-0x1F. The data port PD15-0 runs in slave mode on the RS7000: the SH7709 DMAC moves the
    data on external request (DREQ0), which MAME's DMAC does not do; the driver does those transfers, prompted by the
    drq callback (port_count() says how many bytes the port can give or take now).
*/
class s1r72104_device : public device_t, public nscsi_device_interface, public nscsi_slot_card_interface
{
public:
	s1r72104_device(const machine_config &mconfig, const char *tag, device_t *owner, u32 clock = 0);

	auto drq_cb() { return m_drq_cb.bind(); }
	auto irq_cb() { return m_irq_cb.bind(); }

	u8 read(offs_t reg);
	void write(offs_t reg, u8 data);
	bool irq() const;
	int port_count() const;             // bytes the data port can deliver (data in) or accept (data out) now
	bool port_out() const { return m_dma && m_out; }
	bool port_last(int size) const { return m_out ? m_port_left < u32(size) : !m_count; }   // final, shorter unit
	u8 port_byte_r();
	void port_byte_w(u8 data);
	bool swap() const { return m_reg[CONFIG0] & 0x04; }   // 16-bit port: first byte on PD15-8

	virtual void scsi_ctrl_changed() override;

protected:
	virtual void device_start() override ATTR_COLD;
	virtual void device_reset() override ATTR_COLD;

private:
	enum : u8 {
		MAININT = 0x00, SCSIINT1, SCSIINT2, RESET = 0x07, SCSIMODE0 = 0x09, SCSIMODE1, SCSICTL, SCSIDATA, SYNCMODE,
		OWNID, SDID, SELTIME, FIFOCTL, FIFODATA, NDMASIZE, COMMAND, DMACTL = 0x17, DTBC2 = 0x19, DTBC1, DTBC0,
		CONFIG0, CONFIG1, TEST, REVISION
	};
	// MAININT
	static constexpr u8 M_GOOD = 0x80, M_SABT = 0x40, M_EXEC = 0x20, M_DTCMP = 0x02, M_ASCMP = 0x01;
	// SCSIINT1 / SCSIINT2
	static constexpr u8 I1_SELTO = 0x20, I1_BFREE = 0x08, I1_ILPHS = 0x04, I2_SRST = 0x40, I2_CMDER = 0x08;

	enum class st : u8 { IDLE, SEL_BUSFREE, SEL_ARB, SEL_WAIT_BSY, XFER, RST, WAIT };
	// one phase of a transfer command
	struct xstep { u8 phase; bool out, dma, reload; };

	devcb_write_line m_drq_cb;
	devcb_write_line m_irq_cb;
	bool m_irq = false;
	void update_irq()
	{
		bool i = irq();
		if (i != m_irq)
		{
			m_irq = i;
			m_irq_cb(i ? ASSERT_LINE : CLEAR_LINE);
		}
	}
	emu_timer *m_timer = nullptr;
	u8 m_reg[0x20] = {};
	u8 m_fifo[16] = {};
	int m_fifo_rd = 0, m_fifo_n = 0;
	st m_state = st::IDLE;
	bool m_connected = false;
	bool m_ack = false;                 // ACK asserted, waiting for the target to drop REQ
	bool m_ack_held = false;            // ACK left asserted after the last byte of a command (until Negate_ACK)
	bool m_in_step = false, m_step_again = false;
	xstep m_steps[2] = {};
	int m_nsteps = 0, m_cur = 0;
	bool m_out = false, m_dma = false;  // current step direction, DMA (DTBC count) or non-DMA (NDMASIZE count)
	bool m_port = false;                // DMA through the data port (else through FIFODATA)
	bool m_sent = false;                // reload step: a byte went since NDMASIZE was set again
	u32 m_count = 0;                    // DMA: bytes left on the SCSI side
	u32 m_port_left = 0;                // DMA out: bytes the port has still to give
	bool m_drq = false;
	u8 m_cdb[16] = {};                  // command bytes sent, for the log
	int m_cdb_n = 0;

	void step();
	void step_once();
	void command(u8 cmd);
	void start_xfer(const std::initializer_list<xstep> &steps);
	void begin_step();
	void end_command(u8 mainint, u8 int1 = 0, u8 int2 = 0);
	void release_bus();
	void negate_ack();
	void update_drq();
	void fifo_clear() { m_fifo_rd = m_fifo_n = 0; }
	void fifo_push(u8 d) { if (m_fifo_n < 16) m_fifo[(m_fifo_rd + m_fifo_n++) & 15] = d; }
	u8 fifo_pop() { if (!m_fifo_n) return 0; u8 d = m_fifo[m_fifo_rd]; m_fifo_rd = (m_fifo_rd + 1) & 15; m_fifo_n--; return d; }
	u32 dtbc() const { u32 n = (m_reg[DTBC2] << 16) | (m_reg[DTBC1] << 8) | m_reg[DTBC0]; return n ? n : 0x1000000; }
	void set_dtbc(u32 n) { m_reg[DTBC2] = n >> 16; m_reg[DTBC1] = n >> 8; m_reg[DTBC0] = n; }
	TIMER_CALLBACK_MEMBER(timer_cb);
};

DEFINE_DEVICE_TYPE(S1R72104, s1r72104_device, "s1r72104", "Epson S1R72104 SCSI controller")

s1r72104_device::s1r72104_device(const machine_config &mconfig, const char *tag, device_t *owner, u32 clock)
	: device_t(mconfig, S1R72104, tag, owner, clock)
	, nscsi_device_interface(mconfig, *this)
	, nscsi_slot_card_interface(mconfig, *this, DEVICE_SELF)
	, m_drq_cb(*this)
	, m_irq_cb(*this)
{
}

void s1r72104_device::device_start()
{
	m_timer = timer_alloc(FUNC(s1r72104_device::timer_cb), this);
}

void s1r72104_device::device_reset()
{
	std::fill(std::begin(m_reg), std::end(m_reg), 0);
	m_reg[SCSIMODE0] = 0x80;
	m_reg[NDMASIZE] = 0xff;
	fifo_clear();
	m_timer->adjust(attotime::never);
	m_state = st::IDLE;
	m_connected = m_ack = m_ack_held = m_dma = m_out = m_port = false;
	m_nsteps = m_cur = 0;
	m_count = m_port_left = 0;
	release_bus();
	m_scsi_bus->ctrl_wait(m_scsi_refid, S_ALL, S_ALL);
	update_drq();
}

void s1r72104_device::release_bus()
{
	m_scsi_bus->data_w(m_scsi_refid, 0);
	m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_ALL);
	m_ack = m_ack_held = false;
}

void s1r72104_device::negate_ack()
{
	if (m_ack_held)
	{
		m_ack_held = false;
		m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_ACK);
	}
}

bool s1r72104_device::irq() const
{
	u8 m = m_reg[MAININT] & (M_GOOD | M_SABT | M_ASCMP | ((m_reg[SCSIMODE0] & 0x40) ? 0 : M_DTCMP));
	return (m_reg[SCSIMODE0] & 0x80) && (m || m_reg[SCSIINT1] || m_reg[SCSIINT2]);
}

u8 s1r72104_device::read(offs_t reg)
{
	reg &= 0x1f;
	switch (reg)
	{
	case MAININT:
		return (m_reg[MAININT] & 0xe3) | (m_reg[SCSIINT1] ? 0x10 : 0) | (m_reg[SCSIINT2] ? 0x08 : 0);
	case SCSICTL: {
		// live bus lines, active high: ACK ATN SEL BSY REQ MSG I/O C/D
		u32 c = m_scsi_bus->ctrl_r();
		return (c & S_ACK ? 0x80 : 0) | (c & S_ATN ? 0x40 : 0) | (c & S_SEL ? 0x20 : 0) | (c & S_BSY ? 0x10 : 0)
			| (c & S_REQ ? 0x08 : 0) | (c & S_MSG ? 0x04 : 0) | (c & S_INP ? 0x02 : 0) | (c & S_CTL ? 0x01 : 0);
	}
	case SCSIDATA:
		return m_scsi_bus->data_r();
	case FIFOCTL:
		return (m_fifo_n == 16 ? 0x02 : 0) | (m_fifo_n ? 0 : 0x01);
	case FIFODATA: {
		u8 d = fifo_pop();
		if (!machine().side_effects_disabled())
			step();
		return d;
	}
	case COMMAND:
	case REVISION:
	default:
		return m_reg[reg];
	}
}

void s1r72104_device::write(offs_t reg, u8 data)
{
	reg &= 0x1f;
	switch (reg)
	{
	case MAININT: m_reg[MAININT] &= ~(data & (M_GOOD | M_SABT | M_DTCMP | M_ASCMP)); break;
	case SCSIINT1:
	case SCSIINT2: m_reg[reg] &= ~data; break;
	case RESET: device_reset(); break;
	case SCSICTL:
	case SCSIDATA: m_reg[reg] = data; break;   // direct control of the lines (SCSIMODE1 DIRECT): not used by the OS
	case FIFOCTL:
		if (data & 0x04)
			fifo_clear();
		step();
		break;
	case FIFODATA:
		fifo_push(data);
		step();
		break;
	case NDMASIZE:
		m_reg[NDMASIZE] = data;
		m_sent = false;
		step();
		break;
	case COMMAND:
		command(data);
		break;
	case DMACTL:
		m_reg[DMACTL] = data & 3;
		step();
		break;
	case TEST:
	case REVISION: break;
	default: m_reg[reg] = data; break;
	}
	update_irq();
}

void s1r72104_device::end_command(u8 mainint, u8 int1, u8 int2)
{
	if (m_reg[COMMAND] == 0x1a && m_fifo_n == 2)
		KLOG(LOG_SCSI, "scsi: end 1a status %02x message %02x\n", m_fifo[m_fifo_rd], m_fifo[(m_fifo_rd + 1) & 15]);
	else
		KLOG(LOG_SCSI, "scsi: end %02x main %02x int1 %02x int2 %02x\n", m_reg[COMMAND], mainint, int1, int2);
	if (m_dma)
		mainint |= M_DTCMP;
	m_reg[MAININT] = (m_reg[MAININT] & ~M_EXEC) | mainint;
	m_reg[SCSIINT1] |= int1;
	m_reg[SCSIINT2] |= int2;
	m_state = st::IDLE;
	m_timer->adjust(attotime::never);
	m_nsteps = m_cur = 0;
	m_dma = false;
	update_drq();
	update_irq();
}

void s1r72104_device::command(u8 cmd)
{
	m_reg[COMMAND] = cmd;
	if (cmd >= 0x12)
		KLOG(LOG_SCSI, "scsi: command %02x count %d fifo %d\n", cmd, cmd == 0x13 || cmd == 0x15 ? int(dtbc()) : m_reg[NDMASIZE], m_fifo_n);
	else
		KLOG(LOG_SCSI, "scsi: command %02x (target %d)\n", cmd, m_reg[SDID] & 7);
	bool busy = m_reg[MAININT] & M_EXEC;
	switch (cmd)
	{
	case 0x01:   // Abort_SCSI
		if (busy)
		{
			if (m_state == st::SEL_ARB || m_state == st::SEL_WAIT_BSY || !m_connected)
				release_bus();
			else
				m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_ACK | S_ATN);
			m_ack = false;
			end_command(M_SABT);
		}
		return;
	case 0x04:   // Assert_RST: RST for 768 x 50 ns, then bus free and SRST
		m_reg[MAININT] |= M_EXEC;
		m_state = st::RST;
		m_scsi_bus->data_w(m_scsi_refid, 0);
		m_scsi_bus->ctrl_w(m_scsi_refid, S_RST, S_ALL);
		m_connected = m_ack = false;
		m_timer->adjust(attotime::from_nsec(768 * 50));
		return;
	case 0x07:   // Assert_ATN (no interrupt)
		if (m_connected)
			m_scsi_bus->ctrl_w(m_scsi_refid, S_ATN, S_ATN);
		return;
	case 0x08:   // SEL_MSG_clear (SCAM, no interrupt)
		return;
	case 0x11:   // Negate_ACK (no interrupt): ACK left asserted by the last byte of the previous command
		if (!busy)
		{
			negate_ack();
			step();
		}
		return;
	case 0x05:   // Busfree: target mode only, ignored in initiator mode
		return;
	}

	if (busy)
	{
		m_reg[SCSIINT2] |= I2_CMDER;
		return;
	}

	switch (cmd)
	{
	case 0x09: case 0x0a: case 0x0b:   // selections
		m_reg[MAININT] |= M_EXEC;
		m_state = st::SEL_BUSFREE;
		if (cmd == 0x0a)
			start_xfer({ { S_PHASE_MSG_OUT, true, false, false }, { S_PHASE_COMMAND, true, false, true } });
		else if (cmd == 0x0b)
			start_xfer({ { S_PHASE_COMMAND, true, false, false } });
		else
			m_nsteps = 0;
		m_state = st::SEL_BUSFREE;
		step();
		return;
	case 0x0c: case 0x0d: case 0x0e: case 0x0f:   // target mode and reselection: nobody ever answers
		m_reg[MAININT] |= M_EXEC;
		m_state = st::WAIT;
		return;
	}

	if (!m_connected)
	{
		m_reg[SCSIINT2] |= I2_CMDER;
		return;
	}
	switch (cmd)
	{
	case 0x12: start_xfer({ { S_PHASE_COMMAND,  true,  false, false } }); break;   // Command_Out
	case 0x13: start_xfer({ { S_PHASE_DATA_OUT, true,  true,  false } }); break;   // DMA_Data_Out
	case 0x14: start_xfer({ { S_PHASE_DATA_OUT, true,  false, false } }); break;   // Non-DMA_Data_Out
	case 0x15: start_xfer({ { S_PHASE_DATA_IN,  false, true,  false } }); break;   // DMA_Data_In
	case 0x16: start_xfer({ { S_PHASE_DATA_IN,  false, false, false } }); break;   // Non-DMA_Data_In
	case 0x17: m_reg[NDMASIZE] = 1; start_xfer({ { S_PHASE_STATUS, false, false, false } }); break;   // Status_In
	case 0x18: start_xfer({ { S_PHASE_MSG_IN,   false, false, false } }); break;   // Message_In
	case 0x19:                                                                       // Message_Out
		m_scsi_bus->ctrl_w(m_scsi_refid, S_ATN, S_ATN);
		start_xfer({ { S_PHASE_MSG_OUT, true, false, false } });
		break;
	case 0x1a:                                                                       // Status_Message
		m_reg[NDMASIZE] = 1;
		start_xfer({ { S_PHASE_STATUS, false, false, false }, { S_PHASE_MSG_IN, false, false, true } });
		break;
	default:
		m_reg[SCSIINT2] |= I2_CMDER;
		return;
	}
	m_reg[MAININT] |= M_EXEC;
	m_state = st::XFER;
	begin_step();
	negate_ack();   // a transfer command first lets go of the ACK of the previous one
	step();
}

void s1r72104_device::start_xfer(const std::initializer_list<xstep> &steps)
{
	m_nsteps = 0;
	for (const auto &s : steps)
		m_steps[m_nsteps++] = s;
	m_cur = 0;
}

void s1r72104_device::begin_step()
{
	const xstep &s = m_steps[m_cur];
	m_out = s.out;
	m_dma = s.dma;
	m_sent = false;
	m_cdb_n = 0;
	m_port = m_dma && !(m_reg[DMACTL] & 0x02);
	if (m_dma)
	{
		m_count = m_port_left = dtbc();
		if (m_port)
			fifo_clear();
	}
	else if (s.reload && s.phase == S_PHASE_MSG_IN)
		m_reg[NDMASIZE] = 1;   // Status_Message: one message byte after the status
	update_drq();
}

TIMER_CALLBACK_MEMBER(s1r72104_device::timer_cb)
{
	switch (m_state)
	{
	case st::RST:
		m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_ALL);
		end_command(0, 0, I2_SRST);
		break;
	case st::SEL_ARB:
		// arbitration won (nobody else arbitrates): selection, the initiator and target IDs on the data bus
		m_scsi_bus->data_w(m_scsi_refid, (1 << (m_reg[OWNID] & 7)) | (1 << (m_reg[SDID] & 7)));
		m_scsi_bus->ctrl_w(m_scsi_refid, S_SEL | (m_reg[COMMAND] == 0x0a ? S_ATN : 0), S_SEL | S_ATN);
		m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_BSY);
		m_state = st::SEL_WAIT_BSY;
		// timeout: SELTIME x 2^15 x 50 ns (0 = none)
		m_timer->adjust(m_reg[SELTIME] ? attotime::from_nsec(u64(m_reg[SELTIME]) * 32768 * 50) : attotime::never);
		step();
		break;
	case st::SEL_WAIT_BSY:
		release_bus();
		end_command(0, I1_SELTO);
		break;
	default:
		break;
	}
}

void s1r72104_device::scsi_ctrl_changed()
{
	step();
}

void s1r72104_device::step()
{
	if (m_in_step)
	{
		m_step_again = true;
		return;
	}
	m_in_step = true;
	do
	{
		m_step_again = false;
		step_once();
	} while (m_step_again);
	m_in_step = false;
	update_drq();
	update_irq();
}

void s1r72104_device::step_once()
{
	u32 ctrl = m_scsi_bus->ctrl_r();

	if (m_connected && !(ctrl & S_BSY) && m_state != st::SEL_WAIT_BSY)
	{
		// bus free: the target let go. Reported also outside a command: the OS waits for this interrupt at the end
		// of every transaction (ISR 8c101454 sets 8c546bd8, read by 8c117820), otherwise it ends with error -586
		m_connected = false;
		release_bus();
		if (m_state == st::XFER)
			end_command(0, I1_BFREE);
		else
			m_reg[SCSIINT1] |= I1_BFREE;
		return;
	}

	switch (m_state)
	{
	case st::SEL_BUSFREE:
		if (!(ctrl & (S_BSY | S_SEL)))
		{
			m_connected = false;
			m_scsi_bus->data_w(m_scsi_refid, 1 << (m_reg[OWNID] & 7));
			m_scsi_bus->ctrl_w(m_scsi_refid, S_BSY, S_BSY);
			m_state = st::SEL_ARB;
			m_timer->adjust(attotime::from_nsec(2400));   // arbitration delay
		}
		break;

	case st::SEL_WAIT_BSY:
		if (ctrl & S_BSY)
		{
			m_timer->adjust(attotime::never);
			m_scsi_bus->data_w(m_scsi_refid, 0);
			m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_SEL);
			m_connected = true;
			if (!m_nsteps)
				end_command(M_GOOD);
			else
			{
				m_state = st::XFER;
				begin_step();
				m_step_again = true;
			}
		}
		break;

	case st::XFER: {
		const xstep &s = m_steps[m_cur];
		if (m_ack)
		{
			if (ctrl & S_REQ)
				break;
			// the byte is taken. After the last one of the command ACK stays asserted (the OS waits for it after
			// the command phase and negates it with Negate_ACK or the next transfer command)
			bool scsi_done = m_dma ? !m_count : s.reload ? m_sent && !m_reg[NDMASIZE] : !m_reg[NDMASIZE];
			m_scsi_bus->data_w(m_scsi_refid, 0);
			m_ack = false;
			if (scsi_done && m_cur == m_nsteps - 1)
				m_ack_held = true;
			else
				m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_ACK);
		}

		// end of this phase?
		bool done;
		if (m_dma)
			done = !m_count && (m_out || !m_port || !m_fifo_n);
		else if (s.reload)
			done = m_sent && !m_reg[NDMASIZE];
		else
			done = !m_reg[NDMASIZE];
		if (done)
		{
			if (s.phase == S_PHASE_COMMAND && m_cdb_n)
			{
				std::string t;
				for (int i = 0; i < m_cdb_n; i++)
					t += util::string_format(" %02x", m_cdb[i]);
				KLOG(LOG_SCSI, "scsi: id %d cdb%s\n", m_reg[SDID] & 7, t);
				m_cdb_n = 0;
			}
			if (++m_cur < m_nsteps)
			{
				begin_step();
				m_step_again = true;
			}
			else
				end_command(M_GOOD);
			break;
		}

		if (!(ctrl & S_REQ))
			break;
		if ((ctrl & S_PHASE_MASK) != s.phase)
		{
			end_command(0, I1_ILPHS);
			break;
		}
		if (m_dma && !(m_reg[DMACTL] & 0x01))
			break;   // waiting for DTGO
		if ((m_dma && !m_count) || (!m_dma && !m_reg[NDMASIZE]))
			break;   // DMA in: the port has still to empty the FIFO; reload step: waiting for NDMASIZE
		if (m_out)
		{
			if (!m_fifo_n)
				break;   // waiting for the CPU or the port to fill the FIFO
			u8 d = fifo_pop();
			bool last = m_dma ? m_count == 1 : m_reg[NDMASIZE] == 1;
			if (s.phase == S_PHASE_MSG_OUT && last)
				m_scsi_bus->ctrl_w(m_scsi_refid, 0, S_ATN);   // ATN off before ACK of the last message byte
			if (s.phase == S_PHASE_COMMAND && m_cdb_n < 16)
				m_cdb[m_cdb_n++] = d;
			m_scsi_bus->data_w(m_scsi_refid, d);
		}
		else
		{
			if (m_fifo_n == 16)
				break;   // waiting for the CPU or the port to read the FIFO
			fifo_push(m_scsi_bus->data_r());
		}
		if (m_dma)
			m_count--;
		else
			m_reg[NDMASIZE]--;
		m_sent = true;
		m_ack = true;
		m_scsi_bus->ctrl_w(m_scsi_refid, S_ACK, S_ACK);
		m_step_again = true;
		break;
	}

	default:
		break;
	}
}

int s1r72104_device::port_count() const
{
	if (!m_port || m_state != st::XFER)
		return 0;
	if (m_out)
		return std::min<u32>(m_port_left, 16 - m_fifo_n);
	return m_fifo_n;
}

void s1r72104_device::update_drq()
{
	bool drq = port_count() > 0;
	if (drq != m_drq || drq)
	{
		m_drq = drq;
		m_drq_cb(drq ? ASSERT_LINE : CLEAR_LINE);
	}
}

u8 s1r72104_device::port_byte_r()
{
	if (!m_port || m_out)
		return 0;
	return fifo_pop();
}

void s1r72104_device::port_byte_w(u8 data)
{
	if (!m_port || !m_out || !m_port_left)
		return;
	fifo_push(data);
	m_port_left--;
}


namespace {

class rs7000_state : public driver_device
{
public:
	rs7000_state(const machine_config &mconfig, device_type type, const char *tag)
		: driver_device(mconfig, type, tag)
		, m_maincpu(*this, "maincpu")
		, m_lcdc(*this, "lcdc")
		, m_mdin(*this, "mdin")
		, m_mdout(*this, "mdout%c", 'a')
		, m_smc(*this, "smartmedia")
		, m_swp30(*this, "swp30")
		, m_console(*this, "console")
		, m_rows(*this, "ROW%u", 0U)
		, m_config(*this, "CONFIG")
		, m_panel(*this, "PANEL")
		, m_leds(*this, "led_%02x", 0U)
		, m_digits(*this, "digit%u", 0U)
		, m_knobout(*this, "knob%u", 0U)
		, m_effsel_out(*this, "effsel")
		, m_spc(*this, "scsi:6:spc")
	{ }

	void rs7000(machine_config &config) ATTR_COLD;

private:
	required_device<sh7709_device> m_maincpu;
	required_device<sed1330_device> m_lcdc;
	required_device<midi_port_device> m_mdin;
	required_device_array<midi_port_device, 2> m_mdout;
	required_device<nand_device> m_smc;
	required_device<swp30_device> m_swp30;
	required_device<bitbanger_device> m_console;   // SCI0 console on the host: -bitb socket.127.0.0.1:PORT

	// SmartMedia slot (firmware 8c122a38-8c130b90, task SMD): data port 0xB8080000, write-only control latch
	// 0xB80C0000 (bit 0 card selected, bit 2 ALE, bit 3 CLE, bit 5 card power; bit 4 cleared before power-up),
	// PCDR bit 1 = writable (1, 0 = write-protect seal), bit 2 = busy (1), bit 3 = card inserted (1). The card is a 32 MB NAND (ID EC 75, 512+16 byte
	// pages, 32 pages per block) kept as NVRAM (nvram/rs7000/smartmedia, raw pages with spare area): a card
	// image made by scripts/smartmedia.py can be copied there.
	u8 m_smctl = 0;
	u8 smc_data_r();
	void smc_data_w(u8 data);
	void smc_ctl_w(u8 data);
	required_ioport_array<11> m_rows;
	required_ioport m_config;
	required_ioport m_panel;

	// MIDI lines at 31250 baud (8N1): MAME's MIDI ports work bit by bit, the SCIF models byte by byte.
	// MIDI IN -> SCIF1 receive; SCIF1 transmit -> MIDI OUT A; SCIF2 transmit -> MIDI OUT B.
	emu_timer *m_rx_timer = nullptr;
	int m_rx_bit = -1;       // -1 idle, 0-7 data bits, 8 stop bit
	u8 m_rx_shift = 0;
	int m_rx_level = 1;
	void midi_rx_w(int state);
	TIMER_CALLBACK_MEMBER(midi_rx_tick);
	struct mtx_t { std::deque<u8> q; int bit = -1; u8 cur = 0; emu_timer *timer = nullptr; };
	mtx_t m_mtx[2];
	void midi_tx_byte(int port, u8 data);
	TIMER_CALLBACK_MEMBER(midi_tx_tick);
	output_finder<0xa1> m_leds;      // LED code = latch * 16 + bit (yamaha-rs7000 led_codes.tsv), 0xA0 = EFFECT
	output_finder<4> m_digits;       // 7-segment displays (LED codes 0x30-0x67, segments a-g + dot)
	output_finder<32> m_knobout;     // knob positions, for the layout
	output_finder<> m_effsel_out;    // position of the MASTER EFFECT type selector, for the layout

	// panel: key matrix and LEDs
	u16 m_sw_row = 0;
	emu_timer *m_led_timer = nullptr;
	void sw_row_w(u16 data) { m_sw_row = data; }
	u8 sw_in_r();
	TIMER_CALLBACK_MEMBER(led_update);

	void map(address_map &map) ATTR_COLD;
	void lcdc_map(address_map &map) ATTR_COLD;
	void palette_init(palette_device &palette) ATTR_COLD;
	u32 screen_update(screen_device &screen, bitmap_ind16 &bitmap, const rectangle &cliprect);
	void machine_start() override ATTR_COLD;
	void machine_reset() override ATTR_COLD;

	// SH7709 A/D converter (only a register stub in MAME): conversions end at once. The 22 panel knobs reach it
	// through four TC74HC4052 multiplexers selected by PCDR bits 7-6: slot = mux * 8 + channel (AN0-AN7), the same
	// index as the firmware's result buffer 0x8C5046FA. ADCSR CH bit 2 selects the scan group AN0-3 / AN4-7.
	// Knob of each slot, found in the emulator from the MIDI CC sent (factory Knob Assign) and the LCD:
	//   ch0: 0 BEAT STRETCH*, 8 CLOCK SHIFT*, 16 SWING*        (* by elimination, to be checked)
	//   ch1: 1 DRY/VARI (CC94), 9 DELAY/CHO (CC93), 17 REVERB (CC91)
	//   ch2: 2 TRACK VOLUME (CC7), 10 LFO SPEED (CC76), 18 LFO DEPTH (CC16)
	//   ch3: 3 ATTACK (CC73), 11 DECAY (CC75), 19 SUSTAIN (CC18)
	//   ch4: 4 RELEASE (CC72), 12 PITCH BEND, 20 PORTAMENTO TIME (CC5)
	//   ch5: 5 CUTOFF (CC74), 13 RESONANCE (CC71), 21 ENV. DEPTH (CC19)
	//   ch6: 6 / 14 / 22 Control Knob 1 / 2 / 3 (master effect), ch7: 7 Control Knob 4. Other slots unused.
	u8 m_adcsr = 0, m_adcr = 0;
	u8 m_knob[32];
	// port C data: bits 7-6 knob multiplexer select, bit 5 EFFECT LED (0 = lit), bit 4 DREQ gate, bit 0 input (switch code
	// 0x59). MAME's stub does not read back what was written, so it is kept here
	u8 m_pcdr = 0;
	// bits 3-1 are inputs from the SmartMedia slot: card inserted, busy (the NAND model is never busy), writable
	// (0 = write-protect seal on the card; firmware 8c130ec0 wants it at 1 in 8 samples, 50 ms apart)
	u8 pcdr_r()
	{
		u8 conf = m_config->read();
		return (m_pcdr & 0xf0) | ((conf & 0x02) ? 0x08 : 0x00) | ((conf & 0x04) ? 0x00 : 0x02);
	}
	void pcdr_w(u8 data) { m_pcdr = data; }
	// port D data: bit 3 board enable (set by main), bit 0 input = [EFFECT ON/OFF] switch, code 0x58 (8c05bc2c)
	u8 m_pddr = 0;
	u8 pddr_r() { return (m_pddr & 0xfe) | (m_panel->read() & 0x01); }
	void pddr_w(u8 data) { m_pddr = data; }
	// AIEB2 I/O expansion board (option on CN16, Owner's Manual p.20, AIEB2 service manual). The CPU sees one
	// write-only 8-bit latch at 0xB8140000 (/CS6 slot 5) and two input pins on port G; everything else on the
	// board is serial audio (MEL lines from the SWP30 into the GAW gate array, 3 x AK4393 DAC = AS1-AS6, DIT2 =
	// DIGITAL/OPTICAL OUT, DIR2 + AD1893 SRC = DIGITAL/OPTICAL IN). Latch bits (driver 8c114bfc-8c115d70):
	//   bit 0 serial clock (pulsed 1 -> 0 per bit, 8c114f70), bit 4 serial data (LSB first)
	//   bit 1 DIR2 load (0 = DIR2 shifts its 32-bit status out on PGDR bit 3, 8c11509c)
	//   bit 2 low alone: 25-bit words to the GAW (8c114cfe, fields from the battery SRAM 0x18000028-2B packed by
	//         8c0fc216; 0x550 at boot)
	//   bits 2-3 low: words to the transmit side (6 or 34 bits, 8c114f9a, DIT2/SRC [?]); all high when idle
	//   bit 5 presence test: the board returns it inverted on PGDR bit 2 (probe 8c114d98, at boot 8c010178 ->
	//         "AIEB1 exist" / "AIEB1 is not exist" on the console)
	// Without the board both port G pins read 0 (probe result 2 = absent).
	u8 m_aieb_latch = 0xff;
	u64 m_aieb_sr = 0;
	int m_aieb_bits = 0;
	u32 m_aieb_gaw = 0;
	bool aieb_present() { return m_config->read() & 0x20; }
	void aieb_w(u8 data);
	void aieb_flush(u8 sel);
	u8 pgdr_r()
	{
		if (!aieb_present())
			return 0x00;
		// bit 3: DIR2 status data, always 0 (no digital input connected)
		return BIT(m_aieb_latch, 5) ? 0x00 : 0x04;
	}
	// MASTER EFFECT type selector: an 8-position rotary switch on row 9 of the key matrix (codes 0x48-0x4F,
	// ISOLATION ... SLICE), one contact always closed. Set by the panel layout through panel_w (kind 4)
	u8 m_effsel = 0;
	u8 ad_data_r(offs_t offset)
	{
		int mux = (m_pcdr >> 6) & 3;
		int ch = ((m_adcsr & 4) ? 4 : 0) + ((offset >> 2) & 3);
		return (offset & 2) ? 0x00 : m_knob[mux * 8 + ch];   // ADDRxH = bits 9-2, ADDRxL = bits 1-0 (0)
	}

	// The four rotary encoders under the LCD (Knob 1-4) on port F (see pfdr_r)
	s32 m_enc_pending[4] = {};
	u64 m_pfdr_reads = 0;
	u8 pfdr_r();

	// Service port for the panel layout script (area 7, MAGIC + 0x10): 32-bit writes, (kind << 24) | (index << 16)
	// | value: kind 1 = encoder steps (signed 16 bit), kind 2 = knob position (0-255), kind 3 = knob steps,
	// kind 4 = effect type selector position (0-7).
	void panel_w(u32 data);
	u8 ad_ctrl_r(offs_t offset) { return offset ? m_adcr : (m_adcsr | 0x80); }   // ADF = 1: conversion done
	void ad_ctrl_w(offs_t offset, u8 data) { if (offset) m_adcr = data; else m_adcsr = data & 0x7f; }

	// ---- Kernel replacement (uITRON 3.0 subset) ----
	// The real kernel (flash 0x00000-0x1FFFF) is not available. At reset we do what it would have done before
	// starting the OS (copy block A to RAM, set up registers), and the exception vectors are tiny SH stubs that
	// report to the driver through a "magic" port in the unused area 7. The driver then implements the
	// services (trapa #31), the task switching, and the dispatch of interrupts to the handlers registered by
	// the OS with def_int. Everything runs in exception context, where the caller's r0-r7 are in bank 0.
	static constexpr u32 KERN_VBR   = 0x8c000000;  // kernel RAM 0x8C000000-0x8C00FFFF, unused by the OS
	static constexpr u32 IDLE_PC    = KERN_VBR + 0x800;  // sleep ; trapa #0x80 ; bra (no task ready)
	static constexpr u32 HRET_PC    = KERN_VBR + 0x820;  // trapa #0x81             (interrupt handler returned)
	static constexpr u32 TEXIT_PC   = KERN_VBR + 0x840;  // trapa #0x82             (task function returned)
	static constexpr u32 MAIN_STACK = 0x8c00f000;  // stack of main (the kernel's initial task, ID 1)
	static constexpr u32 IDLE_STACK = 0x8c00ff00;
	static constexpr u32 MPL_BASE   = 0x8c600000;  // memory pool "share": RAM 0x8C5B95A4-0x8C6FFFFF is never used by the OS
	static constexpr u32 STK_BASE   = 0x8c680000;  // task stacks, allocated upwards
	static constexpr u32 INT_STACK  = 0x8c6f0000;  // interrupt handlers
	static constexpr u32 OS_ENTRY   = 0x8c010040;  // main
	static constexpr u32 MAGIC      = 0x1c000000;  // area 7, never used by the RS7000
	static constexpr int TICK_MS    = 2;   // kernel time unit: the OS's ms delay calls tslp_tsk((ms+1)/2) (8c11770c),
	                                       // and its 1 ms TMU0 handler signals the kernel (trapa #26) every other tick
	static constexpr u32 SR_MD = 0x40000000, SR_RB = 0x20000000, SR_BL = 0x10000000;

	struct sh_ctx { u32 r[16]; u32 pc, sr, pr, gbr, mach, macl; };
	enum { TS_NONE = 0, TS_DORMANT, TS_READY, TS_WAIT };
	enum { W_NONE = 0, W_SLEEP, W_DELAY, W_SEM, W_FLG, W_MBX, W_MPL };
	struct tcb {
		int state = TS_NONE, susp = 0, pri = 0, ipri = 0, wupcnt = 0;
		u32 name = 0, exinf = 0, entry = 0, stack_top = 0, stksz = 0;
		sh_ctx ctx = {};
		int wait = W_NONE, wobj = 0;
		u32 wptn = 0, wmode = 0, wptr = 0, wsize = 0;
		bool timed = false;
		attotime deadline;
	};
	struct sem_t { bool exists = false; u32 cnt = 0, exinf = 0, name = 0; std::list<int> q; };
	struct flg_t { bool exists = false; u32 ptn = 0, atr = 0, exinf = 0, name = 0; std::list<int> q; };
	struct mbx_t { bool exists = false; std::deque<u32> msg; std::list<int> q; };
	struct mpl_t { bool exists = false; u32 base = 0, size = 0; std::map<u32, u32> free, used; std::list<int> q; };
	struct inth_t { u32 handler = 0, sr = 0; };
	struct frame_t { sh_ctx ctx; };

	std::array<tcb, 64> m_tsk;
	std::array<sem_t, 64> m_sem;
	std::array<flg_t, 32> m_flg;
	std::array<mbx_t, 32> m_mbx;
	std::array<mpl_t, 8> m_mpl;
	std::map<u32, inth_t> m_inth;
	std::list<int> m_ready;          // ready queue by priority; the running task is the first one of its priority
	std::vector<frame_t> m_frames;   // interrupted contexts while handlers run
	int m_cur = 0;                   // running task, 0 = idle
	bool m_dsp_off = false;          // loc_cpu
	attotime m_next_deadline = attotime::never;   // earliest timeout among waiting tasks
	u32 m_stk_next = STK_BASE;
	u64 m_svc_count = 0;
	std::set<u32> m_t29_seen;
	std::map<u32, u64> m_int_count;   // handler starts per INTEVT (shown by dump_tasks)
	u64 m_entries = 0;
	size_t m_max_nest = 0;
	bool m_stats = false;
	std::vector<double> m_f8_times;   // service/interrupt statistics, only with -verbose
	std::map<s32, u64> m_svc_hist;
	std::map<u32, u64> m_svc_task, m_svc_pc;

	void magic_w(offs_t offset, u32 data);
	void magic2_w(offs_t offset, u32 data) { panel_w(data); }
	void kernel_svc();
	void kernel_exit();
	void kernel_stop(const char *why);
	void dump_tasks();
	static const char *svc_name(s32 code);

	// CPU addresses: P1/P2 are folded onto the 29-bit physical space, P4 (0xE0000000-) is the on-chip area
	static u32 phys(u32 a) { return a >= 0xe0000000 ? a : (a & 0x1fffffff); }
	u32 rd32(u32 a) { return m_maincpu->space(AS_PROGRAM).read_dword(phys(a)); }
	// DMAC channel ch has ended with its interrupt enabled (CHCR IE and TE): DEI, level-triggered
	bool dma_end(int ch) { return (m_maincpu->space(AS_PROGRAM).read_dword(0x0400002c + ch * 0x10) & 6) == 6; }
	u16 rd16(u32 a) { return m_maincpu->space(AS_PROGRAM).read_word(phys(a)); }
	void wr32(u32 a, u32 d) { m_maincpu->space(AS_PROGRAM).write_dword(phys(a), d); }
	void wr16(u32 a, u16 d) { m_maincpu->space(AS_PROGRAM).write_word(phys(a), d); }
	void save_ctx(sh_ctx &c);
	void load_ctx(const sh_ctx &c);
	void load_idle();
	void set_ret(s32 ercd) { m_maincpu->m_sh2_state->m_rbnk[0][0] = u32(ercd); }
	u32 ureg(int n) { return m_maincpu->m_sh2_state->m_rbnk[0][n]; }   // caller's r0-r7
	u32 &ssr() { return m_maincpu->m_sh2_state->m_ssr; }
	u32 spc() { return m_maincpu->m_sh2_state->m_spc; }

	tcb *task(int id) { return (id > 0 && id < int(m_tsk.size()) && m_tsk[id].state != TS_NONE) ? &m_tsk[id] : nullptr; }
	void rq_add(int id, bool head = false);
	void rq_remove(int id) { m_ready.remove(id); }
	bool in_handler() const { return !m_frames.empty(); }
	s32 wait_cur(int type, int obj, s32 tmout);
	void release(int id, s32 ercd);
	void process_timeouts();
	int int_level(u32 intevt);
	void start_handler(u32 intevt);
	void flg_check(int id);
	void mpl_check(int id);
	u32 mpl_alloc(mpl_t &p, u32 size);
	bool mpl_free(mpl_t &p, u32 addr);
	attotime now() { return m_maincpu->local_time(); }

	// SCSI controller SPC7214 (Epson S1R72104, device above) on a MAME SCSI bus. Registers are bytes on the low lane
	// of 16-bit words (reg n at +2n). Interrupt on IRQ1 (INTEVT 0x620). The data port is read and written by the
	// SH7709 DMAC on external request (channel 0, CHCR RS = 0): done here, MAME's DMAC only does auto-request.
	required_device<s1r72104_device> m_spc;
	emu_timer *m_scsi_dma_timer = nullptr;
	bool m_scsi_dma_busy = false, m_scsi_dma_again = false;
	u16 scsi_r(offs_t offset) { return m_spc->read(offset); }
	void scsi_w(offs_t offset, u16 data) { m_spc->write(offset, data); }
	void scsi_drq_w(int state) { if (state) scsi_dma_service(); }
	// IRQ1 also goes to MAME's INTC (IRL1, INTEVT 0x620) so that the kernel is entered at once: the OS polls the
	// controller in tight loops and expects its handler to have run (bus free after each command). The entry only
	// drops the line; the handler starts through virtual_int as usual, i.e. only above the current mask.
	void scsi_irq_w(int state)
	{
		m_maincpu->set_input_line(SH4_IRL1, state);
	}
	void scsi_dma_service();
	bool scsi_dma_run();
	TIMER_CALLBACK_MEMBER(scsi_dma_retry) { scsi_dma_service(); }
	bool scsi_irq() const { return m_spc->irq(); }
	u16 pdma_r(offs_t offset, u16 mem_mask);
	void pdma_w(offs_t offset, u16 data, u16 mem_mask);

	// SWP30B tone generator (0x14000000, 64 slots x 64 registers of 16 bits): MAME's swp30 device (it needs its
	// internal quarter-sine table sin-table.bin in the rom path). Its wave memory is m_wave below. Overridden here:
	// the wave memory access engine (slot registers 0x0E/0x0F of slots 2-5), emulated for the firmware's protocol:
	//   0x11C/0x11E address (32-bit words), 0x19C/0x19E count, 0x21C command (0x5000 write, 0x9000 read burst),
	//   0x21E status, 0x29C/0x29E data (high/low; a write is committed on the low half, a read advances on it).
	u16 m_tg[0x1000] = {};
	u32 m_wv_adr = 0, m_wv_size = 0, m_wv_val = 0;
	u16 m_wv_cmd = 0;
	// sparse wave memory: 32M words of 32 bits (25-bit word address, as the SWP30 sees it), 64K-word pages.
	// Without dumps the mask ROM area reads 0; samples loaded from the SmartMedia land here through engine "A".
	std::vector<std::unique_ptr<u32[]>> m_wave;
	// dumped wave ROMs (rs7000_ic068.bin = bits 31-16, rs7000_ic065.bin = bits 15-0, 16-bit little-endian files),
	// SWP30 words 0-0x3FFFFF; empty when the files are missing
	static constexpr u32 WROM_WORDS = 0x400000;
	std::vector<u32> m_wrom_data;
	const u32 *m_wrom = nullptr;
	bool wrom_load();
	bool m_style_rom = false;   // rs7000_ic093.bin found (otherwise flash 0x400000-0x5FFFFF reads erased)
	u32 wave_rd(u32 a)
	{
		a &= 0x1ffffff;
		if (m_wrom && a < WROM_WORDS) return m_wrom[a];
		if (a < m_vpcm.size()) return m_vpcm[a];
		auto &p = m_wave[a >> 16];
		return p ? p[a & 0xffff] : 0;
	}
	// Virtual wave ROM (roms/rs7000/vrom.bin, made by scripts/vrom_rs7k.py from vrom/): PCM placed from word 0 of
	// the ROM area, and for each wave ROM address used by the preset drum kits the sample that replaces it.
	// The firmware's addresses come from its wave tables (0x803272E0 / 0x803156F4), so the voice parameters stay
	// the firmware's: only address, length, loop and pitch of the slot are changed at key-on.
	struct vrom_entry { u32 start, len; u16 pitch; };
	std::vector<u32> m_vpcm;
	std::unordered_map<u32, vrom_entry> m_vmap;
	void vrom_load();
	bool vrom_remap(address_space &sp, int ch);
	void wave_wr(u32 a, u32 d)
	{
		a &= 0x1ffffff;
		auto &p = m_wave[a >> 16];
		if (!p) p = std::make_unique<u32[]>(0x10000);   // value-initialised: zeros
		p[a & 0xffff] = d;
	}
	void wave_half_wr(u32 h, u16 d)   // h = 16-bit position: word h/2, low half first (as the SWP30 reads 16-bit samples)
	{
		u32 v = wave_rd(h >> 1);
		v = (h & 1) ? (v & 0x0000ffff) | (u32(d) << 16) : (v & 0xffff0000) | d;
		wave_wr(h >> 1, v);
	}
	u32 swp30_wave_r(offs_t offset) { return wave_rd(offset); }
	void swp30_wave_map(address_map &map) ATTR_COLD;
	u16 tg_r(offs_t offset);
	void tg_w(offs_t offset, u16 data);
	template<int R> u16 tgo_r() { return tg_r(R >> 1); }
	template<int R> void tgo_w(u16 data) { tg_w(R >> 1, data); }

	// Second window of /CS5 (0x14040000): wave/sample transfer engine "A" and effect registers (reference/08-hardware.md
	// 5.2). Registers are stored; transfers complete at once (the current position 0x33C/0x33E reads past any end).
	u16 m_asic2[0x400] = {};
	// 0x7FE: status of the sample upload FIFOs (data words to 0x61C / 0x61E, loader 8c1859d4): bits 13 / 9 = FIFO
	// full, bits 12 / 8 = transfer done. Transfers complete at once, so the FIFOs are always empty and done.
	// Sample upload (loader 8c1859d0, mode 1 = channel 1, 2 = channel 2, 3 = both interleaved): 0x204 mode, wave
	// address 0x23C/0x23E (ch 1) or 0x27C/0x27E (ch 2, 16-bit units in the sample RAM), size in 32-bit words 0x25C/0x25E or 0x29C/0x29E,
	// 0x206 = 0x100 start / 0 end, then 16-bit samples to the FIFO 0x61C (ch 1) / 0x61E (ch 2). Here every FIFO
	// write goes straight into m_wave, two samples per word, low half first.
	u32 m_wa_pos[2] = {};   // current 16-bit position of each channel

	// Sampling recorder of the same chip (the SSI, IC057 SLA512TH: on the block diagram it sits between the SWP30B
	// MEL ports, the DAC and the wave DRAM; the ADC only reaches the SWP30B on MELI0). Firmware 8c185c10/8c185d34
	// (start), 8c185ea4 (status), 8c185f48 (stop):
	//   0x204 bits 1-0 (shadow 0x8C5B93B0): 0 = channel A, 1 = channel B, 2 = both (stereo, B after A)
	//   0x33C/0x33E start of A, 0x37C/0x37E start of B (16-bit units in the sample RAM, as the upload engine);
	//     read back, the same registers give the current write position
	//   0x35C/0x35E, 0x39C/0x39E length in 32-bit words (2 samples each)
	//   0x206 bit 0 (shadow 0x8C5B93B2) = record, bit 1 = loop (circular pre-recording before the trigger,
	//     8c173452: the firmware watches the position wrap); without it the channel stops at the end
	//   0x3E0 / 0x3E2 / 0x3E4: input level, the firmware takes the absolute value (8c185ea4, meter 8c17398e).
	// Input: MELO port 0 of the SWP30B (A = right slot of MAME's swp30, B = left, see ssi_sample). In sampling standby the firmware routes the ADC
	// (MELI0/1) there and listens to MELI port 4 (MELI8/9 -> MEG m2e/m2f), so the chip passes the stream back
	// on that port: done here too (input monitor).
	// Read engine (wave_read_block 8c185770, and 8c0fd6xx for the DMAC used by SAVE): channel 1 address 0x2BC/0x2BE
	// and length 0x2DC/0x2DE, channel 2 0x2FC/0x2FE and 0x31C/0x31E (16-bit units in the sample RAM and 32-bit
	// words, as the recorder and the upload); 0x206 = 0x1000 go; data from the FIFOs 0x63C (channel 1) / 0x63E
	// (channel 2), status 0x7FE bits 4 / 0 = FIFO empty (never here). 0x204 bits 13-12 = 00 for channel 1 alone
	// (argument 0, used by SAVE on the sample RAM, so not "wave ROM" as reference/08-hardware.md 5.2 guessed),
	// 10 for one channel (1, 2), 11 for both (3): the sample RAM is read in every case.
	u32 m_rd_pos[2] = {};   // 16-bit position in the SWP30 wave space
	u16 rd_next(int ch)
	{
		const u32 h = m_rd_pos[ch];
		if (!machine().side_effects_disabled())
			m_rd_pos[ch] = (h + 1) & 0x3ffffff;
		const u32 w = wave_rd(h >> 1);
		return (h & 1) ? w >> 16 : w & 0xffff;
	}
	void rd_start()
	{
		const u16 mode = m_asic2[0x204 >> 1];
		const u32 base = 0x1000000 << 1;
		for (int ch = 0; ch < 2; ch++)
		{
			const u16 *a = &m_asic2[(ch ? 0x2fc : 0x2bc) >> 1];
			m_rd_pos[ch] = base + (((u32(a[0]) << 16) | a[1]) & 0x1ffffff);
		}
		KLOG(LOG_WAVE, "%9.4f read (mode %04x): %07x (%x words) / %07x (%x words)\n", machine().time().as_double(), mode,
				m_rd_pos[0], (u32(m_asic2[0x2dc >> 1]) << 16) | m_asic2[0x2de >> 1], m_rd_pos[1], (u32(m_asic2[0x31c >> 1]) << 16) | m_asic2[0x31e >> 1]);
	}

	struct rec_t { u32 start = 0, pos = 0, end = 0; bool on = false; };
	rec_t m_rec[2];
	u16 m_rec_ctl = 0;
	s16 m_rec_peak[3] = {};
	// A/D test input (environment variable RS7K_ADC_WAV = a WAV file, PCM 16/24 bit, mono or stereo, any rate,
	// played in a loop into MELI0/1, added to the OSD audio input)
	std::vector<s16> m_wavin;   // interleaved L/R at 44.1 kHz
	u32 m_wavin_pos = 0;
	void wavin_load(const char *path);
	void ssi_sample(const std::array<s32, 0x10> &melo, std::array<s32, 0x10> &meli_ext);
	void rec_start()
	{
		const int mode = m_asic2[0x204 >> 1] & 3;
		for (int ch = 0; ch < 2; ch++)
		{
			rec_t &r = m_rec[ch];
			r.on = (mode == 2) || (mode == ch);
			const u16 *a = &m_asic2[(ch ? 0x37c : 0x33c) >> 1], *n = &m_asic2[(ch ? 0x39c : 0x35c) >> 1];
			r.start = r.pos = ((u32(a[0]) << 16) | a[1]) & 0x1ffffff;
			r.end = r.pos + 2 * (((u32(n[0]) << 16) | n[1]) & 0x1ffffff);
			if (r.on)
				KLOG(LOG_WAVE, "%9.4f rec %c: from %07x to %07x%s\n", machine().time().as_double(), 'A' + ch, r.pos, r.end,
						(m_rec_ctl & 2) ? " (loop)" : "");
		}
	}
	u16 asic2_r(offs_t offset)
	{
		offset &= 0x3ff;
		switch (offset)
		{
		case 0x33c >> 1: case 0x37c >> 1: return m_rec[offset == 0x37c >> 1].pos >> 16;
		case 0x33e >> 1: case 0x37e >> 1: return m_rec[offset == 0x37e >> 1].pos & 0xffff;
		case 0x3e0 >> 1: case 0x3e2 >> 1: case 0x3e4 >> 1:
		{
			const int i = (offset - (0x3e0 >> 1));
			const s16 v = m_rec_peak[i];
			if (!machine().side_effects_disabled())
				m_rec_peak[i] = 0;
			return v;
		}
		case 0x63c >> 1: return rd_next(0);
		case 0x63e >> 1: return rd_next(1);
		case 0x7fe >> 1: return 0x1100;
		}
		return m_asic2[offset];
	}
	void asic2_w(offs_t offset, u16 data)
	{
		offset &= 0x3ff;
		m_asic2[offset] = data;
		switch (offset)
		{
		case 0x206 >> 1:
		{
			const u16 old = m_rec_ctl;
			m_rec_ctl = data & 3;
			if (data & 0x1000)
				rd_start();
			if ((data & 1) && !(old & 1))
				rec_start();
			else if (!(data & 1) && (old & 1))
			{
				m_rec[0].on = m_rec[1].on = false;
				KLOG(LOG_WAVE, "%9.4f rec stop at %07x / %07x\n", machine().time().as_double(), m_rec[0].pos, m_rec[1].pos);
			}
			break;
		}
		case 0x33c >> 1: case 0x33e >> 1: case 0x37c >> 1: case 0x37e >> 1:
		{
			const int ch = offset >= (0x37c >> 1);
			const u16 *a = &m_asic2[(ch ? 0x37c : 0x33c) >> 1];
			if (!m_rec[ch].on)
				m_rec[ch].pos = ((u32(a[0]) << 16) | a[1]) & 0x1ffffff;
			break;
		}
		case 0x23e >> 1: case 0x27e >> 1:
		{
			int ch = offset == 0x27e >> 1;
			// in 16-bit units from the start of the sample RAM, which the SWP30 sees at word 0x1000000 (the
			// first sample uploaded by 01BIGBT4.R3A, at 0, is keyed on at 0x1000000; the next at 0xD8 after 0x6C words)
			u32 adr = ((u32(m_asic2[offset - 1]) << 16) | data) & 0x1ffffff;
			m_wa_pos[ch] = (0x1000000 << 1) + adr;
			break;
		}
		case 0x25e >> 1: case 0x29e >> 1:
		{
			int ch = offset == 0x29e >> 1;
			KLOG(LOG_WAVE, "wave A%d: upload word %07x%s, words %x\n", ch + 1, m_wa_pos[ch] >> 1, (m_wa_pos[ch] & 1) ? ".5" : "",
					(u32(m_asic2[offset - 1]) << 16) | data);
			break;
		}
		case 0x61c >> 1: wave_half_wr(m_wa_pos[0]++, data); break;
		case 0x61e >> 1: wave_half_wr(m_wa_pos[1]++, data); break;
		}
	}

	// The two MIDI serial ports: SCIF1 (the "IrDA" channel, 0x04000140) and SCIF2 (0x04000150). In MAME the first
	// one is only a register stub and the second has no interrupts, so both are emulated here. Transmission is
	// immediate (the FIFO is always empty: TDFE and TEND stay set), reception goes through a FIFO.
	struct scif_t { u8 smr = 0, brr = 0, scr = 0, ssr = 0x60, fcr = 0; std::deque<u8> rx; };
	scif_t m_scif[2];
	u8 scif_r(offs_t offset);
	void scif_w(offs_t offset, u8 data);

	// SCI channel 0: the serial debug console (38400 8N1). Transmit only; lines are printed on stdout.
	u8 m_sci_smr = 0, m_sci_brr = 0, m_sci_scr = 0, m_sci_tdr = 0, m_sci_ssr = 0x84, m_sci_scmr = 0;
	std::string m_cons_line;
	u8 m_sci_rdr = 0;
	std::deque<u8> m_cons_rx;         // characters waiting for the receiver (bitbanger, RS7K_CONSOLE)
	std::string m_cons_script;        // RS7K_CONSOLE: typed once the first "CNS >" prompt appears
	bool m_cons_prompt = false;
	emu_timer *m_cons_timer = nullptr;
	u8 sci_r(offs_t offset);
	void sci_w(offs_t offset, u8 data);
	void console_out(u8 c);
	TIMER_CALLBACK_MEMBER(console_rx_tick);
	bool virtual_int(u32 &intevt, u32 target_sr);

	// /CS6 slots that are not emulated yet: log every access
	template <int Slot> u8 cs6_r(offs_t offset);
	template <int Slot> void cs6_w(offs_t offset, u8 data);
	u16 cs4_r(offs_t offset, u16 mem_mask);
	void cs4_w(offs_t offset, u16 data, u16 mem_mask);
	void flash_w(offs_t offset, u16 data, u16 mem_mask);

	// LCDC: 16-bit accesses, controller on the low byte lane (status/data at +0, command/data read at +2)
	u16 lcd_r(offs_t offset);
	void lcd_w(offs_t offset, u16 data);

	static const char *const cs6_names[8];
};

const char *const rs7000_state::cs6_names[8] = {
	"SRAM", "AUX", "SM-DATA", "SM-CTRL", "SW-IN", "AIEB", "CS6-6", "CS6-7" };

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
	if (Slot == 5 && aieb_present())
		aieb_w(data);
}

// AIEB2 latch: collect the serially clocked bits and log every word when the chip selects change
void rs7000_state::aieb_w(u8 data)
{
	u8 old = m_aieb_latch;
	m_aieb_latch = data;
	if ((old ^ data) & 0x0e)
		aieb_flush(old);
	if (!BIT(old, 0) && BIT(data, 0) && m_aieb_bits < 64)
		m_aieb_sr |= u64(BIT(data, 4)) << m_aieb_bits++;
	// the GAW words follow each other without a change of the selects: they are 25 bits long
	if ((data & 0x0e) == 0x0a && m_aieb_bits == 25)
	{
		m_aieb_gaw = u32(m_aieb_sr);
		aieb_flush(data);
	}
}

// sel = latch value while the bits were clocked: bit 2 low = GAW, bits 2-3 low = transmit side (DIT2 / SRC words
// of 6 or 34 bits, target [?]), bit 1 low = DIR2 status read (the bits collected are meaningless)
void rs7000_state::aieb_flush(u8 sel)
{
	if (m_aieb_bits)
	{
		static const char *const target[8] = { "?0", "TX", "?2", "?3", "DIR", "GAW", "DIR", "?7" };
		KLOG(LOG_AIEB, "%9.4f AIEB %-3s %2d bits %09llx\n", machine().time().as_double(), target[(sel >> 1) & 7],
				m_aieb_bits, (unsigned long long)m_aieb_sr);
	}
	m_aieb_sr = 0;
	m_aieb_bits = 0;
}

u8 rs7000_state::smc_data_r()
{
	if (!(m_smctl & 0x20) || !(m_smctl & 0x01) || !(m_config->read() & 0x02))
		return 0xff;
	if (machine().side_effects_disabled())
		return 0xff;
	return m_smc->data_r();
}

void rs7000_state::smc_data_w(u8 data)
{
	if (!(m_smctl & 0x20) || !(m_smctl & 0x01) || !(m_config->read() & 0x02))
		return;
	if (m_smctl & 0x08)
	{
		KLOG(LOG_SMC, "smc: command %02x\n", data);
		m_smc->command_w(data);
	}
	else if (m_smctl & 0x04)
	{
		KLOG(LOG_SMCA, "smc: address %02x\n", data);
		m_smc->address_w(data);
	}
	else
		m_smc->data_w(data);
}

void rs7000_state::smc_ctl_w(u8 data)
{
	if ((data ^ m_smctl) & 0x30)
		KLOG(LOG_SMC, "smc: control %02x\n", data);
	m_smctl = data;
}

// /CS4: the SCSI data port seen by the DMAC in 8-bit mode (the OS uses 0x90000000 when PCTR bit 5 is set)
u16 rs7000_state::cs4_r(offs_t offset, u16 mem_mask)
{
	if (machine().side_effects_disabled())
		return 0;
	u8 d = m_spc->port_byte_r();
	m_spc->scsi_ctrl_changed();
	return d * 0x0101;
}

void rs7000_state::cs4_w(offs_t offset, u16 data, u16 mem_mask)
{
	m_spc->port_byte_w(ACCESSING_BITS_8_15 ? data >> 8 : data);
	m_spc->scsi_ctrl_changed();
}

// /CS5 slot 7: the SCSI data port in 16-bit mode (CONFIG0 SWAP: the first byte on PD15-8)
u16 rs7000_state::pdma_r(offs_t offset, u16 mem_mask)
{
	if (machine().side_effects_disabled())
		return 0;
	u8 a = m_spc->port_byte_r();
	u8 b = m_spc->port_byte_r();
	m_spc->scsi_ctrl_changed();
	return m_spc->swap() ? (a << 8) | b : (b << 8) | a;
}

void rs7000_state::pdma_w(offs_t offset, u16 data, u16 mem_mask)
{
	bool sw = m_spc->swap();
	m_spc->port_byte_w(sw ? data >> 8 : data);
	m_spc->port_byte_w(sw ? data : data >> 8);
	m_spc->scsi_ctrl_changed();
}

// DMAC transfers on external request (DREQ0 from the SCSI port, CHCR RS = 0000, dual address): MAME's DMAC leaves
// these channels alone, so the words are moved here while the controller has them and the channel is enabled.
void rs7000_state::scsi_dma_service()
{
	if (m_scsi_dma_busy)
	{
		m_scsi_dma_again = true;
		return;
	}
	m_scsi_dma_busy = true;
	bool moved;
	do
	{
		m_scsi_dma_again = false;
		moved = scsi_dma_run();
	} while (m_scsi_dma_again || moved);
	m_scsi_dma_busy = false;
	// the channel is not ready yet (or the port waits): look again shortly
	if (m_spc->port_count() > 0)
		m_scsi_dma_timer->adjust(attotime::from_usec(20));
}

bool rs7000_state::scsi_dma_run()
{
	auto &sp = m_maincpu->space(AS_PROGRAM);
	if (!(sp.read_word(0x04000060) & 1))   // DMAOR DME
		return false;
	for (int ch = 0; ch < 2; ch++)   // only channels 0 and 1 have DREQ pins
	{
		u32 base = 0x04000020 + ch * 0x10;
		u32 chcr = sp.read_dword(base + 0x0c);
		if ((chcr & 3) != 1 || ((chcr >> 8) & 15) >= 2)   // DE set, TE clear, external request
			continue;
		u32 sar = sp.read_dword(base), dar = sp.read_dword(base + 4), tcr = sp.read_dword(base + 8) & 0xffffff;
		auto is_port = [](u32 a) { a &= 0x1fffffff; return (a >= 0x141c0000 && a < 0x14200000) || (a >= 0x10000000 && a < 0x10040000); };
		bool rd = is_port(sar), wr = is_port(dar);
		if (rd == wr || rd == m_spc->port_out())
			continue;
		static const int sizes[4] = { 1, 2, 4, 16 };
		int size = sizes[(chcr >> 3) & 3];
		int dm = (chcr >> 14) & 3, sm = (chcr >> 12) & 3;
		auto step_addr = [size](u32 &a, int mode) { if (mode == 1) a += size; else if (mode == 2) a -= size; };
		bool moved = false;
		if (!tcr)
			tcr = 0x1000000;
		while (tcr)
		{
			int n = m_spc->port_count();
			if (n < size && !(n > 0 && m_spc->port_last(size)))
				break;
			if (rd)
			{
				u8 b[16];
				for (int i = 0; i < size; i++)
					b[i] = i < n ? m_spc->port_byte_r() : 0;
				u32 d = dar & 0x1fffffff;
				switch (size)
				{
				case 1: sp.write_byte(d, b[0]); break;
				case 2: sp.write_word(d, (b[0] << 8) | b[1]); break;
				default:
					for (int i = 0; i < size; i += 4)
						sp.write_dword(d + i, (b[i] << 24) | (b[i + 1] << 16) | (b[i + 2] << 8) | b[i + 3]);
					break;
				}
				step_addr(sar, sm);
				step_addr(dar, dm);
			}
			else
			{
				u32 s = sar & 0x1fffffff;
				switch (size)
				{
				case 1: m_spc->port_byte_w(sp.read_byte(s)); break;
				case 2: { u16 w = sp.read_word(s); m_spc->port_byte_w(w >> 8); m_spc->port_byte_w(w); break; }
				default:
					for (int i = 0; i < size; i += 4)
					{
						u32 w = sp.read_dword(s + i);
						for (int j = 24; j >= 0; j -= 8)
							m_spc->port_byte_w(w >> j);
					}
					break;
				}
				step_addr(sar, sm);
				step_addr(dar, dm);
			}
			tcr--;
			moved = true;
			m_spc->scsi_ctrl_changed();   // the controller takes the next bytes from or to the bus
		}
		if (!moved)
			continue;
		sp.write_dword(base, sar);
		sp.write_dword(base + 4, dar);
		sp.write_dword(base + 8, tcr & 0xffffff);
		if (!tcr)
		{
			sp.write_dword(base + 0x0c, chcr | 2);   // TE
			KLOG(LOG_SCSI, "scsi: dma ch%d done %s %08x, chcr %08x\n", ch, rd ? "to" : "from", rd ? dar : sar, chcr);
		}
		return true;
	}
	return false;
}

void rs7000_state::flash_w(offs_t offset, u16 data, u16 mem_mask)
{
	// the OS update is not in the image; anything here is a flash command we do not handle yet
	LOGMASKED(LOG_FLASH, "%08x: write FLASH     %08x = %04x & %04x\n", m_maincpu->pc(), offset * 2, data, mem_mask);
}

// uITRON 3.0 service codes used by the OS (r0 of trapa #31). Names from yamaha-rs7000 reference/02-os-architecture.md
// and the uITRON 3.0 numbering; "(u)" = deduced from the numbering and the call site, not from a string.
const char *rs7000_state::svc_name(s32 code)
{
	switch (code)
	{
	case -7:   return "unl_cpu";
	case -8:   return "loc_cpu";
	case -13:  return "?(-13)";
	case -14:  return "ref_cfg";
	case -17:  return "cre_tsk";
	case -20:  return "ref_tsk";
	case -21:  return "exd_tsk(u)";
	case -22:  return "ext_tsk";
	case -23:  return "sta_tsk";
	case -24:  return "get_tid";
	case -25:  return "ter_tsk(u)";
	case -27:  return "chg_pri";
	case -28:  return "rot_rdq";
	case -33:  return "sus_tsk";
	case -35:  return "rsm_tsk";
	case -37:  return "tslp_tsk(u)";
	case -38:  return "slp_tsk";
	case -39:  return "wup_tsk";
	case -41:  return "cre_flg";
	case -44:  return "ref_flg";
	case -46:  return "wai_flg";
	case -47:  return "clr_flg(u)";
	case -48:  return "set_flg";
	case -49:  return "cre_sem";
	case -52:  return "ref_sem";
	case -53:  return "wai_sem(u)";
	case -55:  return "sig_sem";
	case -57:  return "cre_mbx(u)";
	case -61:  return "rcv_msg(u)";
	case -63:  return "snd_msg(u)";
	case -65:  return "def_int";
	case -84:  return "get_tim";
	case -85:  return "dly_tsk";
	case -137: return "cre_mpl";
	case -140: return "ref_mpl";
	case -141: return "pget_blk(u)";
	case -143: return "rel_blk(u)";
	case -104: return "tget_blk(u)";
	case -171: return "twai_sem(u)";
	default:   return "?";
	}
}

enum : s32 { E_OK = 0, E_NOMEM = -10, E_NOSPT = -17, E_PAR = -33, E_ID = -35, E_NOEXS = -52, E_OBJ = -63,
	E_CTX = -69, E_TMOUT = -85 };

void rs7000_state::vrom_load()
{
	emu_file f(machine().options().media_path(), OPEN_FLAG_READ);
	if (f.open("rs7000/vrom.bin"))
	{
		osd_printf_info("rs7000: no roms/rs7000/vrom.bin (scripts/vrom_rs7k.py): preset voices are silent\n");
		return;
	}
	std::vector<u8> b(f.size());
	if (f.read(b.data(), b.size()) != b.size() || b.size() < 16 || memcmp(b.data(), "RS7KVROM", 8))
		return;
	auto be32 = [&b](size_t o) { return u32(b[o]) << 24 | u32(b[o + 1]) << 16 | u32(b[o + 2]) << 8 | b[o + 3]; };
	const u32 n = be32(8), words = be32(12);
	size_t o = 16;
	if (b.size() < o + n * 16 + size_t(words) * 4 || words > 0x0f00000)   // below the area of the memory test
		return;
	for (u32 i = 0; i < n; i++, o += 16)
		m_vmap[be32(o)] = vrom_entry{ be32(o + 4), be32(o + 8), u16(be32(o + 12) >> 16) };
	m_vpcm.resize(words);
	for (u32 i = 0; i < words; i++, o += 4)
		m_vpcm[i] = be32(o);
	osd_printf_info("rs7000: virtual wave ROM, %u wave addresses, %u words\n", n, words);
}

// slot registers: 0x11 pitch (+0x22), 0x12/0x13 start (+0x24: bit 30 = one shot, low 24 bits = samples before the
// address), 0x14/0x15 loop (+0x28: bit 31 = reverse, bits 30-24 fine tune, low 24 bits = loop length),
// 0x16/0x17 address (+0x2C: bits 31-30 format, 29-27 scale, 24-0 word address of the loop point)
bool rs7000_state::vrom_remap(address_space &sp, int ch)
{
	const offs_t r = 0x14000000 + ch * 0x80;
	const u32 adr = u32(sp.read_word(r + 0x2c)) << 16 | sp.read_word(r + 0x2e);
	if ((adr & 0x1ffffff) >= 0x1000000)
		return false;   // sample RAM: user samples
	auto it = m_vmap.find(adr & 0x1ffffff);
	if (it == m_vmap.end())
		return false;
	const vrom_entry &e = it->second;
	const u32 start = u32(sp.read_word(r + 0x24)) << 16 | sp.read_word(r + 0x26);
	const u32 loop = u32(sp.read_word(r + 0x28)) << 16 | sp.read_word(r + 0x2a);
	const u16 pitch = sp.read_word(r + 0x22);
	const bool oneshot = BIT(start, 30);
	const u32 nadr = e.start + e.len / 2;              // 16-bit format, no scaling; the sample ends at the loop point
	const u32 nstart = (start & 0x40000000) | e.len;
	const u32 nloop = (loop & 0x7f000000) | (oneshot ? 0 : 32);   // then loop on the 64 zero samples that follow
	sp.write_word(r + 0x2c, nadr >> 16);
	sp.write_word(r + 0x2e, nadr & 0xffff);
	sp.write_word(r + 0x24, nstart >> 16);
	sp.write_word(r + 0x26, nstart & 0xffff);
	sp.write_word(r + 0x28, nloop >> 16);
	sp.write_word(r + 0x2a, nloop & 0xffff);
	sp.write_word(r + 0x22, (pitch & 0xc000) | e.pitch);   // natural pitch of the sample at 44.1 kHz
	return true;
}

// The two halves are read from the files themselves rather than from the "swp30" region, so the word layout
// does not depend on how the ROM loader arranges a 32-bit big-endian region.
bool rs7000_state::wrom_load()
{
	std::vector<u8> h(WROM_WORDS * 2), l(WROM_WORDS * 2);
	for (auto [name, buf] : { std::pair<const char *, u8 *>("rs7000/rs7000_ic068.bin", h.data()), { "rs7000/rs7000_ic065.bin", l.data() } })
	{
		emu_file f(machine().options().media_path(), OPEN_FLAG_READ);
		if (f.open(name))
			return false;
		if (f.read(buf, WROM_WORDS * 2) != WROM_WORDS * 2)
		{
			osd_printf_info("rs7000: %s is shorter than 8 MB, wave ROMs not used\n", name);
			return false;
		}
	}
	m_wrom_data.resize(WROM_WORDS);
	for (u32 i = 0; i < WROM_WORDS; i++)
		m_wrom_data[i] = u32(h[2 * i + 1]) << 24 | u32(h[2 * i]) << 16 | u32(l[2 * i + 1]) << 8 | l[2 * i];
	return true;
}

void rs7000_state::ssi_sample(const std::array<s32, 0x10> &melo, std::array<s32, 0x10> &meli_ext)
{
	// MELO port 0 -> recorder, levels, and back on MELI port 4 (MELI8/9). The chip's first channel (A, level
	// 0x3E0, MELI8) is the second slot of the port in MAME's swp30 (its "right"): with the slots in order, the
	// firmware's input monitor (MELI8 routed right, MELI9 left), the L/R meters and the playback of a recorded
	// stereo sample all came out mirrored.
	s16 in[2];
	for (int i = 0; i < 2; i++)
	{
		in[i] = s16(std::clamp<s32>(melo[1 - i] >> 10, -0x8000, 0x7fff));   // 1.0 = 1 << 26
		meli_ext[8 + i] = melo[1 - i];
		rec_t &r = m_rec[i];
		if (r.on)
		{
			wave_half_wr((0x1000000 << 1) + r.pos, u16(in[i]));
			if (++r.pos >= r.end)
			{
				if (m_rec_ctl & 2)
					r.pos = r.start;
				else
					r.on = false;
			}
		}
	}
	const s16 mono = s16((s32(in[0]) + in[1]) / 2);
	const s16 v[3] = { in[0], in[1], mono };
	for (int i = 0; i < 3; i++)
		if (abs(v[i]) > abs(m_rec_peak[i]))
			m_rec_peak[i] = v[i];

	// A/D test input from a WAV file, into the ADC port (MELI0/1)
	if (!m_wavin.empty())
	{
		meli_ext[0] = s32(m_wavin[m_wavin_pos]) << 10;
		meli_ext[1] = s32(m_wavin[m_wavin_pos + 1]) << 10;
		m_wavin_pos += 2;
		if (m_wavin_pos >= m_wavin.size())
			m_wavin_pos = 0;
	}
}

void rs7000_state::wavin_load(const char *path)
{
	// minimal RIFF reader: PCM 16 or 24 bit, 1 or 2 channels; converted to 44.1 kHz stereo (linear interpolation)
	FILE *f = fopen(path, "rb");
	if (!f)
	{
		osd_printf_error("rs7000: RS7K_ADC_WAV: cannot open %s\n", path);
		return;
	}
	std::vector<u8> d;
	u8 buf[65536];
	size_t n;
	while ((n = fread(buf, 1, sizeof(buf), f)) > 0)
		d.insert(d.end(), buf, buf + n);
	fclose(f);
	auto le16 = [&d](size_t o) { return u32(d[o] | (d[o + 1] << 8)); };
	auto le32 = [&d](size_t o) { return u32(d[o] | (d[o + 1] << 8) | (d[o + 2] << 16) | (d[o + 3] << 24)); };
	if (d.size() < 12 || memcmp(&d[0], "RIFF", 4) || memcmp(&d[8], "WAVE", 4))
	{
		osd_printf_error("rs7000: RS7K_ADC_WAV: %s is not a WAV file\n", path);
		return;
	}
	u32 fmt = 0, chans = 0, rate = 0, bits = 0;
	size_t data = 0, dlen = 0;
	for (size_t o = 12; o + 8 <= d.size(); )
	{
		const u32 len = le32(o + 4);
		if (!memcmp(&d[o], "fmt ", 4) && o + 24 <= d.size())
		{
			fmt = le16(o + 8); chans = le16(o + 10); rate = le32(o + 12); bits = le16(o + 22);
		}
		else if (!memcmp(&d[o], "data", 4))
		{
			data = o + 8;
			dlen = std::min<size_t>(len, d.size() - data);
		}
		o += 8 + len + (len & 1);
	}
	if ((fmt != 1 && fmt != 0xfffe) || (chans != 1 && chans != 2) || (bits != 16 && bits != 24) || !rate || !data)
	{
		osd_printf_error("rs7000: RS7K_ADC_WAV: %s: only PCM 16/24 bit, mono or stereo\n", path);
		return;
	}
	const u32 bps = bits / 8, frames = dlen / (bps * chans);
	auto smp = [&](u32 fr, u32 c) -> s32 {
		const size_t o = data + (size_t(fr) * chans + (chans == 2 ? c : 0)) * bps;
		return bps == 2 ? s16(le16(o)) : s16(le16(o + 1));
	};
	const u64 out = u64(frames) * 44100 / rate;
	m_wavin.resize(out * 2);
	for (u64 i = 0; i < out; i++)
	{
		const double t = double(i) * rate / 44100;
		const u32 f0 = std::min<u32>(u32(t), frames - 1), f1 = std::min<u32>(f0 + 1, frames - 1);
		const double fr = t - f0;
		for (u32 c = 0; c < 2; c++)
			m_wavin[i * 2 + c] = s16(smp(f0, c) * (1 - fr) + smp(f1, c) * fr);
	}
	osd_printf_info("rs7000: A/D input from %s (%u Hz, %u bit, %u ch, %.2f s, looped)\n", path, rate, bits, chans, double(frames) / rate);
}

void rs7000_state::machine_start()
{
	m_swp30->set_melo_hook([this](const std::array<s32, 0x10> &melo, std::array<s32, 0x10> &meli_ext) { ssi_sample(melo, meli_ext); });
	if (const char *w = getenv("RS7K_ADC_WAV"))
		wavin_load(w);
	save_item(NAME(m_rec_ctl));
	save_item(NAME(m_rec_peak));
	save_item(STRUCT_MEMBER(m_rec, start));
	save_item(STRUCT_MEMBER(m_rec, pos));
	save_item(STRUCT_MEMBER(m_rec, end));
	save_item(STRUCT_MEMBER(m_rec, on));
	save_item(NAME(m_wavin_pos));
	save_item(NAME(m_rd_pos));
	m_wave.resize(0x200);   // 512 pages of 64K words
	// dumps of the mask ROMs (scripts/dump2mame.py): NO_DUMP entries are still loaded when the files exist.
	// A missing file leaves undefined data in the region, so the files themselves are looked for.
	{
		auto found = [this](const char *name) {
			emu_file f(machine().options().media_path(), OPEN_FLAG_READ);
			return !f.open(std::string("rs7000/") + name);
		};
		m_style_rom = found("rs7000_ic093.bin");
		if (!m_style_rom)
			std::fill_n(memregion("flash")->base() + 0x400000, 0x200000, 0xff);   // erased flash
	}
	if (wrom_load())
		m_wrom = m_wrom_data.data();
	if (m_wrom)
		osd_printf_info("rs7000: wave ROMs IC065/IC068 loaded, virtual wave ROM not used\n");
	else
		vrom_load();
	if (m_style_rom)
		osd_printf_info("rs7000: style ROM IC093 loaded, preset phrases played from it\n");
	// key-on: redirect the voices that point into the missing wave ROM to the virtual ROM (vrom_remap), and trace
	m_maincpu->space(AS_PROGRAM).install_write_tap(0x14000418, 0x1400041f, "keyon", [this](offs_t, u64 &, u64 mmask) {
		if (!(mmask & 0xffff0000)) return;   // 0x1400041C (ctrl 0x10, key on), big-endian lanes
		address_space &sp = m_maincpu->space(AS_PROGRAM);
		u64 mask = 0;
		for (int i = 0; i < 4; i++)   // key-on mask, ctrl 0x0C (slots 63-48) to 0x0F (slots 15-0)
			mask |= u64(sp.read_word(0x14000000 + ((0x40 * ((0x0c + i) >> 1) | 0xe | ((0x0c + i) & 1)) * 2))) << (16 * (3 - i));
		for (int ch = 0; ch < 64; ch++)
			if (BIT(mask, ch))
			{
				const bool hit = (m_config->read() & 0x10) && vrom_remap(sp, ch);
				KLOG(LOG_WAVE, "%9.4f keyon %02d adr %04x%04x start %04x%04x loop %04x%04x pitch %04x%s\n", machine().time().as_double(), ch,
						sp.read_word(0x14000000 + ch * 0x80 + 0x2c), sp.read_word(0x14000000 + ch * 0x80 + 0x2e),
						sp.read_word(0x14000000 + ch * 0x80 + 0x24), sp.read_word(0x14000000 + ch * 0x80 + 0x26),
						sp.read_word(0x14000000 + ch * 0x80 + 0x28), sp.read_word(0x14000000 + ch * 0x80 + 0x2a),
						sp.read_word(0x14000000 + ch * 0x80 + 0x22), hit ? " (vrom)" : "");
			}
	});
	address_space &space = m_maincpu->space(AS_PROGRAM);
	// replace MAME's A/D register stubs (0x04000080-0x04000093)
	space.install_read_handler(0x04000080, 0x0400008f, emu::rw_delegate(*this, FUNC(rs7000_state::ad_data_r)));
	space.install_readwrite_handler(0x04000090, 0x04000093,
			emu::rw_delegate(*this, FUNC(rs7000_state::ad_ctrl_r)), emu::rw_delegate(*this, FUNC(rs7000_state::ad_ctrl_w)));
	// port C data (knob multiplexer, EFFECT LED)
	space.install_readwrite_handler(0x04000124, 0x04000124,
			emu::rw_delegate(*this, FUNC(rs7000_state::pcdr_r)), emu::rw_delegate(*this, FUNC(rs7000_state::pcdr_w)));
	save_item(NAME(m_pcdr));
	// port D data (EFFECT ON/OFF switch)
	space.install_readwrite_handler(0x04000126, 0x04000126,
			emu::rw_delegate(*this, FUNC(rs7000_state::pddr_r)), emu::rw_delegate(*this, FUNC(rs7000_state::pddr_w)));
	save_item(NAME(m_pddr));
	save_item(NAME(m_effsel));
	m_effsel_out = m_effsel;
	save_item(NAME(m_smctl));
	// port G data (AIEB2 presence and DIR2 data)
	space.install_read_handler(0x0400012c, 0x0400012c, emu::rw_delegate(*this, FUNC(rs7000_state::pgdr_r)));
	save_item(NAME(m_aieb_latch));
	save_item(NAME(m_aieb_sr));
	save_item(NAME(m_aieb_bits));
	save_item(NAME(m_aieb_gaw));
	// port F data (encoders)
	space.install_read_handler(0x0400012a, 0x0400012a, emu::rw_delegate(*this, FUNC(rs7000_state::pfdr_r)));
	std::fill(std::begin(m_knob), std::end(m_knob), 0x80);
	for (int i = 0; i < 32; i++)
		m_knobout[i] = 0x80;
	save_item(NAME(m_knob));
	// SCIF1 / SCIF2 (MIDI)
	space.install_readwrite_handler(0x04000140, 0x0400015f,
			emu::rw_delegate(*this, FUNC(rs7000_state::scif_r)), emu::rw_delegate(*this, FUNC(rs7000_state::scif_w)));
	// SCI channel 0 (console): MAME only stores the registers
	space.install_readwrite_handler(0xfffffe80, 0xfffffe8f,
			emu::rw_delegate(*this, FUNC(rs7000_state::sci_r)), emu::rw_delegate(*this, FUNC(rs7000_state::sci_w)));

	m_scsi_dma_timer = timer_alloc(FUNC(rs7000_state::scsi_dma_retry), this);
	m_cons_timer = timer_alloc(FUNC(rs7000_state::console_rx_tick), this);
	// RS7K_CONSOLE: console commands typed after the first prompt ("\n" or a real newline = Enter), for tests
	if (const char *c = getenv("RS7K_CONSOLE"))
	{
		for (const char *q = c; *q; q++)
			if (q[0] == '\\' && q[1] == 'n') { m_cons_script += '\n'; q++; }
			else m_cons_script += *q;
		if (!m_cons_script.empty() && m_cons_script.back() != '\n')
			m_cons_script += '\n';
	}
	m_rx_timer = timer_alloc(FUNC(rs7000_state::midi_rx_tick), this);
	for (int i = 0; i < 2; i++)
		m_mtx[i].timer = timer_alloc(FUNC(rs7000_state::midi_tx_tick), this);
	m_stats = machine().options().verbose();
	machine().add_notifier(MACHINE_NOTIFY_EXIT, machine_notify_delegate(&rs7000_state::dump_tasks, this));
	m_led_timer = timer_alloc(FUNC(rs7000_state::led_update), this);
	m_led_timer->adjust(attotime::from_hz(50), 0, attotime::from_hz(50));

	save_item(NAME(m_adcsr));
	save_item(NAME(m_adcr));
}

void rs7000_state::machine_reset()
{
	address_space &space = m_maincpu->space(AS_PROGRAM);

	// AIEB2 jacks: silent without the board (the firmware still routes AS tracks to MELO 4-6)
	for (int i = 0; i < 8; i++)
		m_swp30->set_output_gain(4 + 8 + i, aieb_present() ? 1.0f : 0.0f);
	m_aieb_latch = 0xff;
	m_aieb_sr = 0;
	m_aieb_bits = 0;

	// block A: flash 0x020000-0x1FFFFF -> SDRAM 0x0C010000 (runs at 0x8C010000)
	for (u32 a = 0x020000; a < 0x200000; a += 4)
		space.write_dword(0x0c010000 + a - 0x020000, space.read_dword(a));

	// boot code the kernel leaves for main (0 = normal start; 1 Test Program, 2 Factory Set, 0x0100-0x0A00 Auto-Load)
	space.write_word(0x0c01003e, 0x0000);

	// Style ROM IC093 (preset phrases) not dumped: every event of a preset phrase reads garbage, the sequencer
	// asserts "[SEQ] play_event(): Illegal Seq Event! 0xff" on the console for each one and falls seconds behind.
	// With the option "Preset phrases: empty tracks" the track start (8c0ea2d4) treats every track without a user
	// phrase as empty: the test "high byte == 0xFE" (mov.w #0xFE,r0 / extu.b r4,r1 / cmp/eq / bt/s) becomes
	// "high byte != 0xF8" (mov #-8,r0 / exts.b r4,r1 / cmp/eq / bf/s). Only the code copied in RAM is changed.
	if (!m_style_rom && (m_config->read() & 0x08) && space.read_word(0x0c0ea304) == 0x9067 && space.read_word(0x0c0ea30c) == 0x614c
			&& space.read_word(0x0c0ea30e) == 0x3100 && space.read_word(0x0c0ea310) == 0x8d1f)
	{
		space.write_word(0x0c0ea304, 0xe0f8);   // mov #-8,r0
		space.write_word(0x0c0ea30c, 0x614e);   // exts.b r4,r1
		space.write_word(0x0c0ea310, 0x8f1f);   // bf/s: empty track unless user phrase
	}
	// The same for the phrase change of a track (8c0ea5e4, also used by step record and the Patch page) and its
	// twin 8c0ea704: a preset phrase (bit 15 clear) took the pointer from the ROM table (*0x8c5265d0, erased:
	// 0xFFFFFFFF), the read cursor started at 0x1B and the event reader walked the boot area up to the version
	// string at flash 0x20000, copying it past an event buffer on the PMON stack: after ~15 notes in step record
	// PMON returned to 0x20202020 and froze display, keys and sound. The preset branch now goes to the empty one.
	if (!m_style_rom && (m_config->read() & 0x08) && space.read_word(0x0c0ea668) == 0x892c && space.read_word(0x0c0ea77c) == 0x892d)
	{
		space.write_word(0x0c0ea668, 0x8921);   // bt 8c0ea6ae (empty) instead of 8c0ea6c4 (preset)
		space.write_word(0x0c0ea77c, 0x8921);   // bt 8c0ea7c2 (empty) instead of 8c0ea7da (preset)
	}

	// exception stubs: general exceptions (VBR+0x100, trapa included), TLB miss (+0x400), interrupts (+0x600).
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
	stub(KERN_VBR + 0x400, 0xa0000000 | (MAGIC + 4));
	stub(KERN_VBR + 0x600, 0xa0000000 | (MAGIC + 8));
	// loops that enter the kernel with private trap numbers
	auto loop = [&space](u32 at, u8 trap)
	{
		u32 p = at & 0x1fffffff;
		space.write_word(p + 0, 0xc300 | trap);   // trapa #trap
		space.write_word(p + 2, 0xaffd);          // bra at
		space.write_word(p + 4, 0x0009);          // nop
	};
	// idle: sleep until an interrupt (the 1 ms TMU0 tick at least), then let the kernel look for a ready task
	space.write_word((IDLE_PC & 0x1fffffff) + 0, 0x001b);   // sleep
	space.write_word((IDLE_PC & 0x1fffffff) + 2, 0xc380);   // trapa #0x80
	space.write_word((IDLE_PC & 0x1fffffff) + 4, 0xaffc);   // bra IDLE_PC
	space.write_word((IDLE_PC & 0x1fffffff) + 6, 0x0009);   // nop
	loop(HRET_PC, 0x81);
	loop(TEXIT_PC, 0x82);

	// kernel objects
	for (auto &t : m_tsk) t = tcb();
	for (auto &s : m_sem) s = sem_t();
	for (auto &f : m_flg) f = flg_t();
	for (auto &b : m_mbx) b = mbx_t();
	for (auto &p : m_mpl) p = mpl_t();
	m_inth.clear();
	m_ready.clear();
	m_frames.clear();
	m_dsp_off = false;
	m_next_deadline = attotime::never;
	m_stk_next = STK_BASE;
	m_svc_count = 0;
	m_sci_ssr = 0x84;
	m_sci_scr = 0;
	m_sci_rdr = 0;
	m_cons_rx.clear();
	m_cons_prompt = false;
	m_cons_timer->adjust(attotime::from_hz(3840), 0, attotime::from_hz(3840));   // 38400 baud, 10 bits per character
	m_cons_line.clear();
	m_scsi_dma_timer->adjust(attotime::never);
	std::fill(std::begin(m_tg), std::end(m_tg), 0);
	std::fill(std::begin(m_asic2), std::end(m_asic2), 0);
	m_wv_adr = m_wv_size = m_wv_val = 0;
	m_wv_cmd = 0;
	for (auto &p : m_wave) p.reset();
	m_wa_pos[0] = m_wa_pos[1] = 0;
	m_scif[0] = scif_t();
	m_scif[1] = scif_t();
	m_rx_bit = -1;
	m_rx_timer->adjust(attotime::never);
	for (int i = 0; i < 2; i++)
	{
		m_mtx[i].q.clear();
		m_mtx[i].bit = -1;
		m_mtx[i].timer->adjust(attotime::never, i);
		m_mdout[i]->write_txd(1);
	}

	// main = initial task, ID 1, highest priority: the tasks it starts run only after it exits (ext_tsk)
	tcb &t = m_tsk[1];
	t.state = TS_READY;
	t.pri = t.ipri = 1;
	t.entry = OS_ENTRY;
	t.stack_top = MAIN_STACK;
	m_ready.push_back(1);
	m_cur = 1;

	m_maincpu->set_state_int(SH4_VBR, KERN_VBR);
	m_maincpu->set_state_int(SH4_R15, MAIN_STACK);
	// privileged, register bank 0, interrupt mask 0: main "enables interrupts" by programming the IPRs (a source at
	// priority 0 never interrupts), so it expects the CPU mask to be open. With mask 15 the SCSI bus scan of main
	// never saw its IRQ1 in time (the bus free after each command) and dropped every device but the first.
	m_maincpu->set_state_int(SH_SR, 0x40000000);
	m_maincpu->set_state_int(SH4_PC, OS_ENTRY);
	KLOG(LOG_KERN, "kernel: block A copied, start at %08x, VBR %08x, SP %08x\n", OS_ENTRY, KERN_VBR, MAIN_STACK);
}

void rs7000_state::kernel_stop(const char *why)
{
	KLOG(LOG_KERN, "kernel: STOP (%s) at %08x, SR %08x, task %d\n", why,
			u32(m_maincpu->state_int(SH4_SPC)), u32(m_maincpu->state_int(SH4_SSR)), m_cur);
	osd_printf_info("rs7000 kernel: stop (%s) at %08x\n", why, u32(m_maincpu->state_int(SH4_SPC)));
	m_maincpu->suspend(SUSPEND_REASON_DISABLE, true);
}

// at exit (with -verbose): where every task is
void rs7000_state::dump_tasks()
{
	static const char *const st[] = { "-", "dormant", "ready", "wait" };
	static const char *const wt[] = { "", "sleep", "delay", "sem", "flg", "mbx", "mpl" };
	osd_printf_verbose("kernel: tasks at %s (running %d)\n", now().as_string(3), m_cur);
	for (int id = 1; id < int(m_tsk.size()); id++)
	{
		tcb &t = m_tsk[id];
		if (t.state == TS_NONE)
			continue;
		std::string name;
		for (int i = 0; i < 8 && t.name; i++) { u8 c = m_maincpu->space(AS_PROGRAM).read_byte(phys(t.name + i)); if (c < 32) break; name += char(c); }
		osd_printf_verbose("  %2d %-8s pri %2d %-7s %-5s obj %2d ptn %08x  pc %08x pr %08x%s\n", id, name, t.pri, st[t.state],
				t.state == TS_WAIT ? wt[t.wait] : "", t.wobj, t.wptn, id == m_cur ? u32(m_maincpu->pc()) : t.ctx.pc, id == m_cur ? u32(m_maincpu->state_int(SH4_PR)) : t.ctx.pr,
				t.susp ? " suspended" : "");
	}
	double secs = now().as_double();
	for (int w = 0; w < int(secs); w += 2)
	{
		int n = std::count_if(m_f8_times.begin(), m_f8_times.end(), [w](double t) { return t >= w && t < w + 2; });
		if (n) osd_printf_verbose("  MIDI clock %2d-%2d s: %.1f/s\n", w, w + 2, n / 2.0);
	}
	osd_printf_verbose("  port F (encoders) reads %.0f/s, pending %d %d %d %d\n", m_pfdr_reads / secs,
			m_enc_pending[0], m_enc_pending[1], m_enc_pending[2], m_enc_pending[3]);
	osd_printf_verbose("  kernel entries %.0f/s, services %.0f/s\n", m_entries / secs, m_svc_count / secs);
	for (auto &c : m_int_count)
		osd_printf_verbose("  interrupt %03x: %.0f/s, level %d\n", c.first, c.second / secs, int_level(c.first));
	osd_printf_verbose("  IPRA %04x IPRB %04x IPRC %04x IPRD %04x IPRE %04x, max nesting %d\n", rd16(0xfffffee2), rd16(0xfffffee4),
			rd16(0x04000016), rd16(0x04000018), rd16(0x0400001a), m_max_nest);
	std::map<s32, u64> top(m_svc_hist.begin(), m_svc_hist.end());
	for (auto &c : m_svc_task)
		if (c.second > m_svc_count / 50)
			osd_printf_verbose("  task %d service %d: %.0f/s\n", c.first >> 16, s16(c.first), c.second / secs);
	for (auto &c : m_svc_pc)
		if (c.second > m_svc_count / 50)
			osd_printf_verbose("  tslp_tsk from %08x: %.0f/s\n", c.first, c.second / secs);
	for (auto &c : m_svc_hist)
		if (c.second > m_svc_count / 50)
			osd_printf_verbose("  service %d %s: %.0f/s\n", c.first, svc_name(c.first), c.second / secs);
	for (int i = 1; i < int(m_flg.size()); i++)
		if (m_flg[i].exists)
			osd_printf_verbose("  flag %2d = %08x\n", i, m_flg[i].ptn);
}

// Registers are accessed directly in the core's state block (public in MAME's SH core): in exception context the
// caller's r0-r7 are in bank 0 (m_rbnk[0]); r8-r15, SPC, SSR, PR, GBR and MAC live in memory, never in DRC host
// registers (only r0-r2 of the current bank, here bank 1, can be).
void rs7000_state::save_ctx(sh_ctx &c)
{
	auto *st = m_maincpu->m_sh2_state;
	for (int i = 0; i < 8; i++)
		c.r[i] = st->m_rbnk[0][i];
	for (int i = 8; i < 16; i++)
		c.r[i] = st->r[i];
	c.pc = st->m_spc;
	c.sr = st->m_ssr;
	c.pr = st->pr;
	c.gbr = st->gbr;
	c.mach = st->mach;
	c.macl = st->macl;
}

void rs7000_state::load_ctx(const sh_ctx &c)
{
	auto *st = m_maincpu->m_sh2_state;
	for (int i = 0; i < 8; i++)
		st->m_rbnk[0][i] = c.r[i];
	for (int i = 8; i < 16; i++)
		st->r[i] = c.r[i];
	st->m_spc = c.pc;
	st->m_ssr = c.sr & ~(SR_RB | SR_BL);
	st->pr = c.pr;
	st->gbr = c.gbr;
	st->mach = c.mach;
	st->macl = c.macl;
}

void rs7000_state::load_idle()
{
	sh_ctx c = {};
	c.r[15] = IDLE_STACK;
	c.pc = IDLE_PC;
	c.sr = SR_MD;   // interrupts enabled
	load_ctx(c);
}

// ready queue: by priority (lower number first); FIFO within a priority, or at the head (preempted task)
void rs7000_state::rq_add(int id, bool head)
{
	int pri = m_tsk[id].pri;
	auto it = m_ready.begin();
	while (it != m_ready.end() && (head ? m_tsk[*it].pri < pri : m_tsk[*it].pri <= pri))
		++it;
	m_ready.insert(it, id);
}

// the running task waits; returns the error code to give back now (blocking: result set at release)
s32 rs7000_state::wait_cur(int type, int obj, s32 tmout)
{
	if (in_handler() || !m_cur)
		return E_CTX;
	if (tmout == 0)
		return E_TMOUT;
	tcb &t = m_tsk[m_cur];
	t.state = TS_WAIT;
	t.wait = type;
	t.wobj = obj;
	t.timed = tmout > 0;
	if (t.timed)
	{
		t.deadline = now() + attotime::from_msec(tmout * TICK_MS);
		m_next_deadline = std::min(m_next_deadline, t.deadline);
	}
	rq_remove(m_cur);
	return E_OK;   // replaced at release
}

void rs7000_state::release(int id, s32 ercd)
{
	tcb &t = m_tsk[id];
	switch (t.wait)
	{
	case W_SEM: m_sem[t.wobj].q.remove(id); break;
	case W_FLG: m_flg[t.wobj].q.remove(id); break;
	case W_MBX: m_mbx[t.wobj].q.remove(id); break;
	case W_MPL: m_mpl[t.wobj].q.remove(id); break;
	}
	t.ctx.r[0] = u32(ercd);
	t.wait = W_NONE;
	t.timed = false;
	t.state = TS_READY;
	if (!t.susp)
		rq_add(id);
}

void rs7000_state::process_timeouts()
{
	attotime n = now();
	if (n < m_next_deadline)
		return;
	m_next_deadline = attotime::never;
	for (int id = 1; id < int(m_tsk.size()); id++)
	{
		tcb &t = m_tsk[id];
		if (t.state == TS_WAIT && t.timed)
		{
			if (t.deadline <= n)
				release(id, t.wait == W_DELAY ? E_OK : E_TMOUT);
			else
				m_next_deadline = std::min(m_next_deadline, t.deadline);
		}
	}
}

// interrupt priority level of a source, from the IPR registers
int rs7000_state::int_level(u32 intevt)
{
	auto ipr = [this](u32 a, int sh) { return (rd16(a) >> sh) & 15; };
	if (intevt == 0x400) return ipr(0xfffffee2, 12);                       // TMU0
	if (intevt == 0x420) return ipr(0xfffffee2, 8);                        // TMU1
	if (intevt == 0x440 || intevt == 0x460) return ipr(0xfffffee2, 4);     // TMU2
	if (intevt >= 0x480 && intevt <= 0x4c0) return ipr(0xfffffee2, 0);     // RTC
	if (intevt >= 0x4e0 && intevt <= 0x540) return ipr(0xfffffee4, 4);     // SCI
	if (intevt == 0x560) return ipr(0xfffffee4, 12);                       // WDT
	if (intevt == 0x580 || intevt == 0x5a0) return ipr(0xfffffee4, 8);     // REF
	if (intevt >= 0x600 && intevt <= 0x660) return ipr(0x04000016, (intevt - 0x600) / 0x20 * 4);  // IRQ0-3
	if (intevt == 0x680 || intevt == 0x6a0) return ipr(0x04000018, (intevt - 0x680) / 0x20 * 4);  // IRQ4-5
	if (intevt == 0x700) return ipr(0x04000018, 12);                       // PINT0-7
	if (intevt == 0x720) return ipr(0x04000018, 8);                        // PINT8-15
	if (intevt >= 0x800 && intevt <= 0x860) return ipr(0x0400001a, 12);    // DMAC
	if (intevt >= 0x880 && intevt <= 0x8e0) return ipr(0x0400001a, 8);     // IrDA / SCIF1
	if (intevt >= 0x900 && intevt <= 0x960) return ipr(0x0400001a, 4);     // SCIF2
	if (intevt == 0x980) return ipr(0x0400001a, 0);                        // ADC
	return 15;
}

// run the handler registered with def_int; the interrupted context is restored when it returns (HRET_PC)
void rs7000_state::start_handler(u32 intevt)
{
	auto h = m_inth.find(intevt);
	if (h == m_inth.end())
	{
		KLOG(LOG_KERN, "kernel: interrupt %03x without handler\n", intevt);
		kernel_stop("interrupt without handler");
		return;
	}
	if (m_stats)
		m_int_count[intevt]++;
	frame_t f;
	save_ctx(f.ctx);
	m_frames.push_back(f);
	m_max_nest = std::max(m_max_nest, m_frames.size());
	sh_ctx c = f.ctx;
	u32 lvl = std::max<u32>(int_level(intevt), (h->second.sr >> 4) & 15);
	c.pc = h->second.handler;
	c.sr = (h->second.sr & ~(SR_RB | SR_BL | 0xf0)) | SR_MD | (lvl << 4);
	c.pr = HRET_PC;
	if (m_frames.size() == 1)
		c.r[15] = INT_STACK;
	load_ctx(c);
}

// interrupt sources emulated by the driver (MAME's SH3 INTC does not know them): level-triggered
bool rs7000_state::virtual_int(u32 &intevt, u32 target_sr)
{
	int mask = (target_sr >> 4) & 15;
	struct { u32 code; bool active; } src[] = {
		{ 0x4e0, (m_sci_ssr & 0x38) && (m_sci_scr & 0x40) },   // SCI ERI (overrun, framing, parity)
		{ 0x500, (m_sci_ssr & 0x40) && (m_sci_scr & 0x40) },   // SCI RXI
		{ 0x520, (m_sci_ssr & 0x80) && (m_sci_scr & 0x80) },   // SCI TXI
		{ 0x620, scsi_irq() },                                  // IRQ1: SCSI controller
		{ 0x800, dma_end(0) },                                  // DEI0-3: MAME's DMAC does the transfers, but its
		{ 0x820, dma_end(1) },                                  // SH3 INTC never gives these a priority (IPRE)
		{ 0x840, dma_end(2) },
		{ 0x860, dma_end(3) },
		{ 0x8a0, (m_scif[0].scr & 0x40) && !m_scif[0].rx.empty() },   // SCIF1 RXI
		{ 0x8e0, (m_scif[0].scr & 0x80) != 0 },                       // SCIF1 TXI (FIFO always empty)
		{ 0x920, (m_scif[1].scr & 0x40) && !m_scif[1].rx.empty() },   // SCIF2 RXI
		{ 0x960, (m_scif[1].scr & 0x80) != 0 },                       // SCIF2 TXI
	};
	for (auto &s : src)
		if (s.active && m_inth.count(s.code) && int_level(s.code) > mask)
		{
			intevt = s.code;
			return true;
		}
	return false;
}

// leaving the kernel: timeouts, task switch (only at task level), pending interrupts of the emulated sources
void rs7000_state::kernel_exit()
{
	process_timeouts();
	if (!in_handler() && !m_dsp_off)
	{
		int next = m_ready.empty() ? 0 : m_ready.front();
		if (next != m_cur)
		{
			if (m_cur && m_tsk[m_cur].state != TS_NONE)
				save_ctx(m_tsk[m_cur].ctx);
			m_cur = next;
			if (next)
				load_ctx(m_tsk[next].ctx);
			else
				load_idle();
		}
	}
	u32 intevt;
	if (virtual_int(intevt, ssr()))
		start_handler(intevt);
}

void rs7000_state::magic_w(offs_t offset, u32 data)
{
	m_entries++;
	switch (offset)
	{
	case 0: // general exception
	{
		u32 expevt = rd32(0xffffffd4);
		if (expevt != 0x160)
		{
			KLOG(LOG_KERN, "kernel: exception EXPEVT %03x\n", expevt);
			kernel_stop("exception");
			return;
		}
		u32 tra = rd32(0xffffffd0) >> 2;
		switch (tra)
		{
		case 0x1f: kernel_svc(); break;
		case 0x1d:          // second service interface (codes 0x80xx in r0): probably kernel-resident services,
		{                   // not identified yet. Answer "done": first word of the r4 buffer = 0, r0 = 0
			u32 code = ureg(0) & 0xffff;
			if (m_t29_seen.insert(code).second)
				KLOG(LOG_KERN, "kernel: trapa #29 code %04x r4=%08x r5=%08x r6=%08x from %08x (first use)\n", code,
						u32(m_maincpu->state_int(SH4_R4_BK0)), u32(m_maincpu->state_int(SH4_R5_BK0)),
						u32(m_maincpu->state_int(SH4_R6_BK0)), u32(m_maincpu->state_int(SH4_SPC)));
			wr16(ureg(4), 0);
			set_ret(E_OK);
			break;
		}
		case 0x1a: break;   // system tick from the OS's TMU0 handler: time comes from the emulated clock
		case 0x80: break;   // idle
		case 0x81:          // interrupt handler returned
			if (m_frames.empty())
			{
				kernel_stop("handler return without frame");
				return;
			}
			load_ctx(m_frames.back().ctx);
			m_frames.pop_back();
			break;
		case 0x82:          // task function returned: ext_tsk
			m_maincpu->m_sh2_state->m_rbnk[0][0] = u32(-22);
			kernel_svc();
			break;
		default:
			KLOG(LOG_KERN, "kernel: unknown trapa #%02x at %08x\n", tra, u32(m_maincpu->state_int(SH4_SPC)));
			break;
		}
		kernel_exit();
		break;
	}
	case 1:
		kernel_stop("TLB miss");
		break;
	case 2: // interrupt from the SH7709 INTC (TMU...)
	{
		u32 intevt = rd32(0x04000000);
		if (intevt == 0x620)   // IRQ1 (SCSI): only a way into the kernel, see scsi_irq_w
			m_maincpu->set_input_line(SH4_IRL1, CLEAR_LINE);
		else
			start_handler(intevt);
		kernel_exit();
		break;
	}
	}
}

void rs7000_state::flg_check(int id)
{
	flg_t &f = m_flg[id];
	for (auto it = f.q.begin(); it != f.q.end(); )
	{
		tcb &t = m_tsk[*it];
		bool ok = (t.wmode & 2) ? (f.ptn & t.wptn) != 0 : (f.ptn & t.wptn) == t.wptn;
		if (!ok) { ++it; continue; }
		wr32(t.wptr, f.ptn);
		if (t.wmode & 1)
			f.ptn = 0;
		int tid = *it;
		it = f.q.erase(it);
		t.wait = W_NONE;   // already out of the queue
		release(tid, E_OK);
	}
}

u32 rs7000_state::mpl_alloc(mpl_t &p, u32 size)
{
	size = (size + 15) & ~15;
	for (auto it = p.free.begin(); it != p.free.end(); ++it)
		if (it->second >= size)
		{
			u32 a = it->first, s = it->second;
			p.free.erase(it);
			if (s > size)
				p.free[a + size] = s - size;
			p.used[a] = size;
			return a;
		}
	return 0;
}

bool rs7000_state::mpl_free(mpl_t &p, u32 addr)
{
	auto u = p.used.find(addr);
	if (u == p.used.end())
		return false;
	u32 size = u->second;
	p.used.erase(u);
	auto n = p.free.emplace(addr, size).first;
	auto next = std::next(n);
	if (next != p.free.end() && n->first + n->second == next->first)
	{
		n->second += next->second;
		p.free.erase(next);
	}
	if (n != p.free.begin())
	{
		auto prev = std::prev(n);
		if (prev->first + prev->second == n->first)
		{
			prev->second += n->second;
			p.free.erase(n);
		}
	}
	return true;
}

void rs7000_state::mpl_check(int id)
{
	mpl_t &p = m_mpl[id];
	while (!p.q.empty())
	{
		tcb &t = m_tsk[p.q.front()];
		u32 a = mpl_alloc(p, t.wsize);
		if (!a)
			break;
		wr32(t.wptr, a);
		release(p.q.front(), E_OK);
	}
}

// trapa #31: service code in r0, parameters in r4-r7 (bank 0, the caller's registers), error code back in r0
void rs7000_state::kernel_svc()
{
	s32 code = s32(ureg(0));
	u32 r4 = ureg(4), r5 = ureg(5), r6 = ureg(6), r7 = ureg(7);
	u32 pc = spc();
	int self = in_handler() ? 0 : m_cur;
	m_svc_count++;
	if (m_stats)
	{
		m_svc_hist[code]++;
		m_svc_task[(self << 16) | (code & 0xffff)]++;
		if (code == -37) m_svc_pc[pc]++;
	}

	KLOG(LOG_SVC, "svc %4d %-12s r4=%08x r5=%08x r6=%08x r7=%08x  task %2d from %08x\n",
			code, svc_name(code), r4, r5, r6, r7, self, pc);

	auto tid = [self](u32 id) { return id ? int(s16(id)) : self; };
	s32 ret = E_OK;
	switch (code)
	{
	// --- tasks ---
	case -17: // cre_tsk(tskid, pk_ctsk{exinf, tskatr, task, itskpri.h, stksz, -, name})
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_tsk.size())) { ret = E_ID; break; }
		if (m_tsk[id].state != TS_NONE) { ret = E_OBJ; break; }
		tcb &t = m_tsk[id];
		t = tcb();
		t.state = TS_DORMANT;
		t.exinf = rd32(r5 + 0);
		t.entry = rd32(r5 + 8);
		t.pri = t.ipri = rd16(r5 + 12);
		t.stksz = rd32(r5 + 16);
		t.name = rd32(r5 + 24);
		t.stack_top = (m_stk_next + t.stksz + 15) & ~15;
		m_stk_next = t.stack_top + 64;   // small gap between stacks
		KLOG(LOG_KERN, "kernel: cre_tsk %2d entry %08x pri %d stack %d at %08x\n", id, t.entry, t.pri, t.stksz, t.stack_top);
		break;
	}
	case -23: // sta_tsk(tskid, stacd)
	{
		tcb *t = task(s16(r4));
		if (!t) { ret = E_NOEXS; break; }
		if (t->state != TS_DORMANT) { ret = E_OBJ; break; }
		t->ctx = sh_ctx();
		t->ctx.r[4] = r5;
		t->ctx.r[15] = t->stack_top;
		t->ctx.pc = t->entry;
		t->ctx.pr = TEXIT_PC;
		t->ctx.sr = SR_MD;
		t->pri = t->ipri;
		t->wupcnt = 0;
		t->susp = 0;
		t->state = TS_READY;
		rq_add(s16(r4));
		KLOG(LOG_KERN, "kernel: sta_tsk %2d\n", s16(r4));
		break;
	}
	case -22: // ext_tsk
	case -21: // exd_tsk
		if (!self) { ret = E_CTX; break; }
		KLOG(LOG_KERN, "kernel: task %d exits (%s)\n", self, svc_name(code));
		rq_remove(self);
		m_tsk[self].state = (code == -21) ? TS_NONE : TS_DORMANT;
		break;
	case -25: // ter_tsk(tskid)
	{
		int id = s16(r4);
		tcb *t = task(id);
		if (!t) { ret = E_NOEXS; break; }
		if (id == self || t->state == TS_DORMANT) { ret = E_OBJ; break; }
		if (t->state == TS_WAIT) { release(id, E_OK); }
		rq_remove(id);
		t->state = TS_DORMANT;
		break;
	}
	case -24: // get_tid(p_tskid): 16-bit ID
		wr16(r4, self);
		break;
	case -20: // ref_tsk(pk_rtsk, tskid)
	{
		int id = tid(r5);
		tcb *t = task(id);
		if (!t) { ret = E_NOEXS; break; }
		static const u32 st[] = { 0, 0x10, 2, 4 };
		u32 stat = (id == m_cur && !in_handler()) ? 1 : st[t->state];
		if (t->susp) stat = (stat == 4) ? 0x0c : 0x08;
		wr32(r4 + 0, t->exinf);
		wr32(r4 + 4, t->pri);
		wr32(r4 + 8, stat);
		break;
	}
	case -27: // chg_pri(tskid, tskpri)
	{
		int id = tid(r4);
		tcb *t = task(id);
		if (!t) { ret = E_NOEXS; break; }
		t->pri = r5 ? int(s16(r5)) : t->ipri;
		if (std::find(m_ready.begin(), m_ready.end(), id) != m_ready.end())
		{
			rq_remove(id);
			rq_add(id);
		}
		break;
	}
	case -28: // rot_rdq(tskpri)
	{
		int pri = r4 ? int(s16(r4)) : (self ? m_tsk[self].pri : 0);
		auto it = std::find_if(m_ready.begin(), m_ready.end(), [&](int i) { return m_tsk[i].pri == pri; });
		if (it != m_ready.end())
		{
			int id = *it;
			m_ready.erase(it);
			rq_add(id);
		}
		break;
	}
	case -33: // sus_tsk(tskid)
	{
		int id = s16(r4);
		tcb *t = task(id);
		if (!t) { ret = E_NOEXS; break; }
		if (id == self || t->state == TS_DORMANT) { ret = E_OBJ; break; }
		if (!t->susp++)
			rq_remove(id);
		break;
	}
	case -35: // rsm_tsk(tskid)
	{
		int id = s16(r4);
		tcb *t = task(id);
		if (!t) { ret = E_NOEXS; break; }
		if (!t->susp) { ret = E_OBJ; break; }
		if (!--t->susp && t->state == TS_READY)
			rq_add(id);
		break;
	}
	case -38: // slp_tsk
	case -37: // tslp_tsk(tmout)
	{
		if (!self) { ret = E_CTX; break; }
		tcb &t = m_tsk[self];
		if (t.wupcnt) { t.wupcnt--; break; }
		ret = wait_cur(W_SLEEP, 0, code == -38 ? -1 : s32(r4));
		break;
	}
	case -39: // wup_tsk(tskid)
	{
		int id = s16(r4);
		tcb *t = task(id);
		if (!t) { ret = E_NOEXS; break; }
		if (id == self || t->state == TS_DORMANT) { ret = E_OBJ; break; }
		if (t->state == TS_WAIT && t->wait == W_SLEEP)
			release(id, E_OK);
		else
			t->wupcnt++;
		// The IDLE task (seq_TaskIdleCtrl, ID 5, lowest priority) wakes SEQR in an endless loop, ~130,000 times a
		// second, so the CPU is never idle and each turn costs two task switches here. Letting it rest one tick
		// (2 ms) after each wakeup changes neither the sequencer timing nor the screens (checked: MIDI clock, PLAY,
		// keys, encoders identical) and makes the emulation 3-7 times faster. Machine Configuration can turn it off.
		if (self == 5 && id == 11 && (m_config->read() & 1))
			ret = wait_cur(W_DELAY, 0, 1);
		break;
	}
	case -85: // dly_tsk(dlytim)
		ret = wait_cur(W_DELAY, 0, std::max<s32>(s32(r4), 1));
		break;
	case -84: // get_tim(pk_tim{utime.h, -, ltime.w}) in ms
	{
		u64 ms = now().as_ticks(1000);
		wr16(r4 + 0, u16(ms >> 32));
		wr32(r4 + 4, u32(ms));
		break;
	}

	// --- semaphores ---
	case -49: // cre_sem(semid, pk_csem{exinf, sematr, isemcnt, name})
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_sem.size())) { ret = E_ID; break; }
		if (m_sem[id].exists) { ret = E_OBJ; break; }
		m_sem[id] = sem_t();
		m_sem[id].exists = true;
		m_sem[id].exinf = rd32(r5 + 0);
		m_sem[id].cnt = rd32(r5 + 8);
		m_sem[id].name = rd32(r5 + 12);
		break;
	}
	case -55: // sig_sem(semid)
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_sem.size()) || !m_sem[id].exists) { ret = E_NOEXS; break; }
		if (!m_sem[id].q.empty())
			release(m_sem[id].q.front(), E_OK);
		else
			m_sem[id].cnt++;
		break;
	}
	case -53:  // wai_sem(semid)
	case -171: // twai_sem(semid, tmout)
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_sem.size()) || !m_sem[id].exists) { ret = E_NOEXS; break; }
		if (m_sem[id].cnt) { m_sem[id].cnt--; break; }
		ret = wait_cur(W_SEM, id, code == -53 ? -1 : s32(r5));
		if (ret == E_OK)
			m_sem[id].q.push_back(self);
		break;
	}
	case -52: // ref_sem(pk_rsem{exinf, wtsk, semcnt}, semid)
	{
		int id = s16(r5);
		if (id <= 0 || id >= int(m_sem.size()) || !m_sem[id].exists) { ret = E_NOEXS; break; }
		wr32(r4 + 0, m_sem[id].exinf);
		wr32(r4 + 4, m_sem[id].q.empty() ? 0 : u32(m_sem[id].q.front()) << 16);
		wr32(r4 + 8, m_sem[id].cnt);
		break;
	}

	// --- event flags ---
	case -41: // cre_flg(flgid, pk_cflg{exinf, flgatr, iflgptn, name})
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_flg.size())) { ret = E_ID; break; }
		if (m_flg[id].exists) { ret = E_OBJ; break; }
		m_flg[id] = flg_t();
		m_flg[id].exists = true;
		m_flg[id].exinf = rd32(r5 + 0);
		m_flg[id].atr = rd32(r5 + 4);
		m_flg[id].ptn = rd32(r5 + 8);
		m_flg[id].name = rd32(r5 + 12);
		break;
	}
	case -48: // set_flg(flgid, setptn)
	case -47: // clr_flg(flgid, clrptn)
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_flg.size()) || !m_flg[id].exists) { ret = E_NOEXS; break; }
		if (code == -48)
		{
			m_flg[id].ptn |= r5;
			flg_check(id);
		}
		else
			m_flg[id].ptn &= r5;
		break;
	}
	case -46: // wai_flg(p_flgptn, flgid, waiptn, wfmode)  wfmode: 2 = OR (else AND), 1 = clear
	{
		int id = s16(r5);
		if (id <= 0 || id >= int(m_flg.size()) || !m_flg[id].exists) { ret = E_NOEXS; break; }
		flg_t &f = m_flg[id];
		bool ok = (r7 & 2) ? (f.ptn & r6) != 0 : (f.ptn & r6) == r6;
		if (ok)
		{
			wr32(r4, f.ptn);
			if (r7 & 1) f.ptn = 0;
			break;
		}
		ret = wait_cur(W_FLG, id, -1);
		if (ret == E_OK)
		{
			tcb &t = m_tsk[self];
			t.wptr = r4; t.wptn = r6; t.wmode = r7;
			f.q.push_back(self);
		}
		break;
	}
	case -44: // ref_flg(pk_rflg{exinf, wtsk, flgptn}, flgid)
	{
		int id = s16(r5);
		if (id <= 0 || id >= int(m_flg.size()) || !m_flg[id].exists) { ret = E_NOEXS; break; }
		wr32(r4 + 0, m_flg[id].exinf);
		wr32(r4 + 4, m_flg[id].q.empty() ? 0 : u32(m_flg[id].q.front()) << 16);
		wr32(r4 + 8, m_flg[id].ptn);
		break;
	}

	// --- mailboxes (codes from the numbering) ---
	case -57: // cre_mbx(mbxid, pk)
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_mbx.size())) { ret = E_ID; break; }
		m_mbx[id] = mbx_t();
		m_mbx[id].exists = true;
		KLOG(LOG_KERN, "kernel: cre_mbx %d\n", id);
		break;
	}
	case -63: // snd_msg(mbxid, pk_msg)
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_mbx.size()) || !m_mbx[id].exists) { ret = E_NOEXS; break; }
		if (!m_mbx[id].q.empty())
		{
			int t = m_mbx[id].q.front();
			wr32(m_tsk[t].wptr, r5);
			release(t, E_OK);
		}
		else
			m_mbx[id].msg.push_back(r5);
		break;
	}
	case -61: // rcv_msg(ppk_msg, mbxid)
	{
		int id = s16(r5);
		if (id <= 0 || id >= int(m_mbx.size()) || !m_mbx[id].exists) { ret = E_NOEXS; break; }
		if (!m_mbx[id].msg.empty())
		{
			wr32(r4, m_mbx[id].msg.front());
			m_mbx[id].msg.pop_front();
			break;
		}
		ret = wait_cur(W_MBX, id, -1);
		if (ret == E_OK)
		{
			m_tsk[self].wptr = r4;
			m_mbx[id].q.push_back(self);
		}
		break;
	}

	// --- variable-size memory pool ---
	case -137: // cre_mpl(mplid, pk_cmpl{exinf, mplatr, mplsz, name})
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_mpl.size())) { ret = E_ID; break; }
		mpl_t &p = m_mpl[id];
		p = mpl_t();
		p.exists = true;
		p.base = MPL_BASE;
		p.size = rd32(r5 + 8);
		p.free[p.base] = p.size;
		KLOG(LOG_KERN, "kernel: cre_mpl %d size %x at %08x\n", id, p.size, p.base);
		break;
	}
	case -141: // pget_blk(p_blk, mplid, blksz)  (blocking get_blk would be the same while memory lasts)
	{
		int id = s16(r5);
		if (id <= 0 || id >= int(m_mpl.size()) || !m_mpl[id].exists) { ret = E_NOEXS; break; }
		u32 a = mpl_alloc(m_mpl[id], r6);
		if (a)
			wr32(r4, a);
		else
		{
			KLOG(LOG_KERN, "kernel: memory pool %d full (%x bytes asked)\n", id, r6);
			ret = E_TMOUT;
		}
		break;
	}
	case -104: // tget_blk(p_blk, mplid, blksz, tmout): seen with tmout 1 for the LSM work area (0x6000 bytes)
	{
		int id = s16(r5);
		if (id <= 0 || id >= int(m_mpl.size()) || !m_mpl[id].exists) { ret = E_NOEXS; break; }
		u32 a = mpl_alloc(m_mpl[id], r6);
		if (a) { wr32(r4, a); break; }
		ret = wait_cur(W_MPL, id, s32(r7));
		if (ret == E_OK)
		{
			m_tsk[self].wptr = r4;
			m_tsk[self].wsize = r6;
			m_mpl[id].q.push_back(self);
		}
		break;
	}
	case -143: // rel_blk(mplid, blk)
	{
		int id = s16(r4);
		if (id <= 0 || id >= int(m_mpl.size()) || !m_mpl[id].exists) { ret = E_NOEXS; break; }
		if (!mpl_free(m_mpl[id], r5)) { ret = E_PAR; break; }
		mpl_check(id);
		break;
	}
	case -140: // ref_mpl(pk_rmpl{exinf, wtsk, frsz, maxsz}, mplid)
	{
		int id = s16(r5);
		if (id <= 0 || id >= int(m_mpl.size()) || !m_mpl[id].exists) { ret = E_NOEXS; break; }
		u32 total = 0, maxsz = 0;
		for (auto &f : m_mpl[id].free) { total += f.second; maxsz = std::max(maxsz, f.second); }
		wr32(r4 + 0, 0);
		wr32(r4 + 4, 0);
		wr32(r4 + 8, total);
		wr32(r4 + 12, maxsz);
		break;
	}

	// --- interrupts and system ---
	case -65: // def_int(dintno, pk_dint{dintatr, inthdr, sr})
		m_inth[r4] = inth_t{ rd32(r5 + 4), rd32(r5 + 8) };
		KLOG(LOG_KERN, "kernel: def_int %03x -> %08x (SR %08x)\n", r4, rd32(r5 + 4), rd32(r5 + 8));
		break;
	case -8: // loc_cpu
		ssr() |= 0xf0;
		if (!in_handler()) m_dsp_off = true;
		break;
	case -7: // unl_cpu
		ssr() &= ~0xf0;
		if (!in_handler()) m_dsp_off = false;
		break;
	case -14: // ref_cfg: nothing useful to report
		break;

	default:
		KLOG(LOG_KERN, "kernel: UNKNOWN service %d r4=%08x r5=%08x r6=%08x r7=%08x task %d from %08x\n",
				code, r4, r5, r6, r7, self, pc);
		ret = E_NOSPT;
		break;
	}
	set_ret(ret);
}

u16 rs7000_state::tg_r(offs_t offset)
{
	offset &= 0xfff;
	switch (offset)
	{
	case 0x101e >> 1:  // control register 0x41 (SWP30B only): busy bits of operations in progress (8c191360)
		return 0;
	case 0x61e >> 1:   // control register 0x19: free-running counter used for delays (8c183b2a); 44.1 kHz assumed
		return u16(m_maincpu->local_time().as_ticks(44100));
	case 0x21e >> 1:   // status: 0 while a write burst is in progress, low byte != 0 when read data is ready
		if (m_wv_cmd == 0x9000)
			return m_wv_size ? 0x00ff : 0xffff;
		return m_wv_size ? 0x0000 : 0xffff;
	case 0x29c >> 1:
		if (m_wv_cmd == 0x9000 && !machine().side_effects_disabled())
			m_wv_val = wave_rd(m_wv_adr);
		return m_wv_val >> 16;
	case 0x29e >> 1:
		if (m_wv_cmd == 0x9000 && m_wv_size && !machine().side_effects_disabled())
		{
			m_wv_adr = (m_wv_adr + 1) & 0x1ffffff;
			m_wv_size--;
		}
		return m_wv_val & 0xffff;
	}
	return m_tg[offset];
}

void rs7000_state::tg_w(offs_t offset, u16 data)
{
	offset &= 0xfff;
	m_tg[offset] = data;
	switch (offset)
	{
	case 0x11c >> 1: m_wv_adr = (m_wv_adr & 0x0000ffff) | (u32(data) << 16); break;
	case 0x11e >> 1: m_wv_adr = (m_wv_adr & 0xffff0000) | data; break;
	case 0x19c >> 1: m_wv_size = (m_wv_size & 0x0000ffff) | (u32(data) << 16); break;
	case 0x19e >> 1: m_wv_size = (m_wv_size & 0xffff0000) | data; break;
	case 0x21c >> 1:
		m_wv_cmd = data;
		if (data)
			KLOG(LOG_WAVE, "wave: %s adr %07x words %x\n", data == 0x5000 ? "write" : data == 0x9000 ? "read " : "cmd? ",
					m_wv_adr, m_wv_size);
		break;
	case 0x29c >> 1: m_wv_val = (m_wv_val & 0x0000ffff) | (u32(data) << 16); break;
	case 0x29e >> 1:
		m_wv_val = (m_wv_val & 0xffff0000) | data;
		if (m_wv_cmd == 0x5000 && m_wv_size)
		{
			wave_wr(m_wv_adr, m_wv_val);
			m_wv_adr = (m_wv_adr + 1) & 0x1ffffff;
			m_wv_size--;
		}
		break;
	}
}

// MIDI IN: a start bit (falling edge) arms a timer that samples the middle of each following bit
void rs7000_state::midi_rx_w(int state)
{
	m_rx_level = state;
	if (m_rx_bit < 0 && !state)
	{
		m_rx_bit = 0;
		m_rx_shift = 0;
		m_rx_timer->adjust(attotime::from_hz(31250) * 3 / 2, 0, attotime::from_hz(31250));
	}
}

TIMER_CALLBACK_MEMBER(rs7000_state::midi_rx_tick)
{
	int level = m_rx_level;
	if (m_rx_bit < 8)
	{
		m_rx_shift |= level << m_rx_bit;
		m_rx_bit++;
		return;
	}
	m_rx_timer->adjust(attotime::never);
	m_rx_bit = -1;
	if (level && (m_scif[0].scr & 0x10))   // stop bit ok, receiver enabled
	{
		if (m_scif[0].rx.size() < 64)
			m_scif[0].rx.push_back(m_rx_shift);
		KLOG(LOG_MIDI, "midi in: %02x\n", m_rx_shift);
	}
}

// MIDI OUT A/B: bytes are queued and shifted out LSB first, start bit 0, stop bit 1
void rs7000_state::midi_tx_byte(int port, u8 data)
{
	if (m_stats && data == 0xf8)
		m_f8_times.push_back(now().as_double());
	mtx_t &t = m_mtx[port];
	t.q.push_back(data);
	if (t.bit < 0)
		t.timer->adjust(attotime::zero, port, attotime::from_hz(31250));
}

TIMER_CALLBACK_MEMBER(rs7000_state::midi_tx_tick)
{
	mtx_t &t = m_mtx[param];
	if (t.bit < 0)
	{
		if (t.q.empty())
		{
			t.timer->adjust(attotime::never, param);
			return;
		}
		t.cur = t.q.front();
		t.q.pop_front();
		t.bit = 0;
		m_mdout[param]->write_txd(0);   // start bit
	}
	else if (t.bit < 8)
		m_mdout[param]->write_txd(BIT(t.cur, t.bit++));
	else
	{
		m_mdout[param]->write_txd(1);   // stop bit
		t.bit = -1;
	}
}

// SCIF registers, per channel: SMR +0, BRR +2, SCR +4, FTDR +6, SSR +8 (16 bit), FRDR +A, FCR +C, FDR +E (16 bit)
u8 rs7000_state::scif_r(offs_t offset)
{
	scif_t &c = m_scif[(offset >> 4) & 1];
	switch (offset & 0xf)
	{
	case 0x0: return c.smr;
	case 0x2: return c.brr;
	case 0x4: return c.scr;
	case 0x9: return c.ssr | (c.rx.empty() ? 0 : 0x03);   // RDF, DR
	case 0xa:
	{
		if (c.rx.empty())
			return 0;
		u8 d = c.rx.front();
		if (!machine().side_effects_disabled())
			c.rx.pop_front();
		return d;
	}
	case 0xc: return c.fcr;
	case 0xf: return std::min<size_t>(c.rx.size(), 16);   // receive count (transmit count is always 0)
	}
	return 0;
}

void rs7000_state::scif_w(offs_t offset, u8 data)
{
	int ch = (offset >> 4) & 1;
	scif_t &c = m_scif[ch];
	switch (offset & 0xf)
	{
	case 0x0: c.smr = data; break;
	case 0x2: c.brr = data; break;
	case 0x4: c.scr = data; break;
	case 0x6:
		if (c.scr & 0x20)
		{
			midi_tx_byte(ch, data);
			KLOG(LOG_MIDI, "midi out %d: %02x t=%.3f\n", ch + 1, data, now().as_double());
		}
		break;
	case 0x9: c.ssr = (c.ssr & data) | 0x60; break;   // flags cleared by writing 0; TEND/TDFE come back at once
	case 0xc:
		c.fcr = data;
		if (data & 0x02) c.rx.clear();   // RFRST
		break;
	}
}

// SCI channel 0 registers (byte registers at even addresses): SMR, BRR, SCR, TDR, SSR, RDR, SCMR
u8 rs7000_state::sci_r(offs_t offset)
{
	switch (offset)
	{
	case 0x0: return m_sci_smr;
	case 0x2: return m_sci_brr;
	case 0x4: return m_sci_scr;
	case 0x6: return m_sci_tdr;
	case 0x8: return m_sci_ssr;
	case 0xa: return m_sci_rdr;
	case 0xc: return m_sci_scmr;
	}
	return 0;
}

void rs7000_state::sci_w(offs_t offset, u8 data)
{
	switch (offset)
	{
	case 0x0: m_sci_smr = data; break;
	case 0x2: m_sci_brr = data; break;
	case 0x4: m_sci_scr = data; break;
	case 0x6: m_sci_tdr = data; break;
	case 0xc: m_sci_scmr = data; break;
	case 0x8:
	{
		// flags 7-3 are cleared by writing 0; clearing TDRE starts the transmission, which we finish at once
		u8 old = m_sci_ssr;
		m_sci_ssr = (m_sci_ssr & (data | 0x07) & 0xf8) | (m_sci_ssr & 0x06) | (data & 0x01);
		if ((old & 0x80) && !(m_sci_ssr & 0x80) && (m_sci_scr & 0x20))
		{
			console_out(m_sci_tdr);
			m_sci_ssr |= 0x84;   // TDRE, TEND
		}
		break;
	}
	}
}

void rs7000_state::console_out(u8 c)
{
	if (m_console->exists())
		m_console->output(c);
	if (c == '\n')
	{
		osd_printf_info("console: %s\n", m_cons_line);
		m_cons_line.clear();
	}
	else if (c != '\r')
		m_cons_line += char(c);
	if (!m_cons_prompt && m_cons_line.size() >= 5 && !m_cons_line.compare(m_cons_line.size() - 5, 5, "CNS >"))
	{
		m_cons_prompt = true;
		for (char ch : m_cons_script)
			m_cons_rx.push_back(ch == '\n' ? '\r' : u8(ch));
	}
}

// SCI0 receiver: at most one character per character time (10 bits at 38400 baud = 260 us), only while the receiver
// is on (SCR.RE) and RDR is free. Our interrupt sources are served when the kernel is left (at least every 1 ms, TMU0
// tick), later than on the chip, so the host side waits for RDRF to clear instead of causing an overrun (ORER).
// Host Enter (LF or CR LF) becomes CR.
TIMER_CALLBACK_MEMBER(rs7000_state::console_rx_tick)
{
	if (m_console->exists())
	{
		u8 buf[64];
		u32 n = m_console->input(buf, sizeof(buf));
		for (u32 i = 0; i < n; i++)
		{
			if (buf[i] == '\n' && !m_cons_rx.empty() && m_cons_rx.back() == '\r')
				continue;
			m_cons_rx.push_back(buf[i] == '\n' ? '\r' : buf[i]);
		}
	}
	if (m_cons_rx.empty() || !(m_sci_scr & 0x10))
		return;
	if (m_sci_ssr & 0x40)
		return;              // RDR still full: the host side waits (no overrun, see above)
	m_sci_rdr = m_cons_rx.front();
	m_cons_rx.pop_front();
	m_sci_ssr |= 0x40;       // RDRF
}

// The CPLD turns each encoder detent into a latched pulse: PTF bit 7-n = step, bit 3-n = direction (1 = up).
// The firmware (8c05ad66, 8c05bed2) counts +1/-1 per pulse and then clears the latch with a pulse on PEDR bit 0.
// One pending step is delivered per read.
u8 rs7000_state::pfdr_r()
{
	if (!machine().side_effects_disabled()) m_pfdr_reads++;
	u8 data = 0;
	for (int n = 0; n < 4; n++)
		if (m_enc_pending[n])
		{
			data |= 0x80 >> n;
			if (m_enc_pending[n] > 0)
				data |= 0x08 >> n;
			if (!machine().side_effects_disabled())
				m_enc_pending[n] += m_enc_pending[n] > 0 ? -1 : 1;
		}
	return data;
}

void rs7000_state::panel_w(u32 data)
{
	int kind = data >> 24, index = (data >> 16) & 0xff;
	s16 value = s16(data & 0xffff);
	switch (kind)
	{
	case 1: if (index < 4) m_enc_pending[index] += value; break;
	case 2: if (index < 32) m_knob[index] = std::clamp<int>(value, 0, 255); break;
	case 3: if (index < 32) m_knob[index] = std::clamp<int>(m_knob[index] + value, 0, 255); break;
	case 4: m_effsel = value & 7; m_effsel_out = m_effsel; break;
	}
	if ((kind == 2 || kind == 3) && index < 32)
		m_knobout[index] = m_knob[index];
}

u8 rs7000_state::sw_in_r()
{
	u8 data = 0;
	for (int r = 0; r < 11; r++)
		if (BIT(m_sw_row, r))
			data |= (r == 9) ? (1 << m_effsel) : m_rows[r]->read();
	return data;
}

// LED state from the firmware's refresh buffer: 10 words at 0x8C5068DE, LED code = word * 16 + bit
TIMER_CALLBACK_MEMBER(rs7000_state::led_update)
{
	address_space &space = m_maincpu->space(AS_PROGRAM);
	for (int w = 0; w < 10; w++)
	{
		u16 v = space.read_word(0x0c5068de + w * 2);
		for (int b = 0; b < 16; b++)
			m_leds[w * 16 + b] = BIT(v, b);
		if (w >= 3 && w <= 6)
			m_digits[w - 3] = v & 0xff;   // segments a..g, dot
	}
	m_leds[0xa0] = BIT(m_pcdr, 5) ^ 1;   // EFFECT LED on PCDR bit 5, active low (led_on 8c03c840 -> 8c03d6a8 clears it)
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
	// SWP30B: MAME's swp30, with the wave access engine, the free-running counter and the busy bits of the driver
	map(0x14000000, 0x14001fff).m(m_swp30, FUNC(swp30_device::map));
	map(0x1400011c, 0x1400011d).rw(FUNC(rs7000_state::tgo_r<0x11c>), FUNC(rs7000_state::tgo_w<0x11c>));
	map(0x1400011e, 0x1400011f).rw(FUNC(rs7000_state::tgo_r<0x11e>), FUNC(rs7000_state::tgo_w<0x11e>));
	map(0x1400019c, 0x1400019d).rw(FUNC(rs7000_state::tgo_r<0x19c>), FUNC(rs7000_state::tgo_w<0x19c>));
	map(0x1400019e, 0x1400019f).rw(FUNC(rs7000_state::tgo_r<0x19e>), FUNC(rs7000_state::tgo_w<0x19e>));
	map(0x1400021c, 0x1400021d).rw(FUNC(rs7000_state::tgo_r<0x21c>), FUNC(rs7000_state::tgo_w<0x21c>));
	map(0x1400021e, 0x1400021f).rw(FUNC(rs7000_state::tgo_r<0x21e>), FUNC(rs7000_state::tgo_w<0x21e>));
	map(0x1400029c, 0x1400029d).rw(FUNC(rs7000_state::tgo_r<0x29c>), FUNC(rs7000_state::tgo_w<0x29c>));
	map(0x1400029e, 0x1400029f).rw(FUNC(rs7000_state::tgo_r<0x29e>), FUNC(rs7000_state::tgo_w<0x29e>));
	map(0x1400061e, 0x1400061f).r(FUNC(rs7000_state::tgo_r<0x61e>));
	map(0x1400101e, 0x1400101f).r(FUNC(rs7000_state::tgo_r<0x101e>));
	map(0x14040000, 0x140407ff).mirror(0x3f800).rw(FUNC(rs7000_state::asic2_r), FUNC(rs7000_state::asic2_w));   // wave transfer / effects
	map(0x14080000, 0x14080003).rw(FUNC(rs7000_state::lcd_r), FUNC(rs7000_state::lcd_w));         // SED1335
	map(0x140c0000, 0x140c003f).mirror(0x3ffc0).rw(FUNC(rs7000_state::scsi_r), FUNC(rs7000_state::scsi_w));   // SCSI
	// LEDs: +0 = row select (one-hot, active low, 10 rows), 0x14140000 = data of the row (16 bits). The firmware
	// multiplexes them from the 1 ms TMU0 handler (8c03c304); we read its refresh buffer instead (led_update)
	map(0x14100000, 0x1413ffff).nopw();
	map(0x14140000, 0x1417ffff).nopw();
	map(0x14180000, 0x14180001).mirror(0x3fffe).w(FUNC(rs7000_state::sw_row_w));                  // key matrix row (one-hot)
	map(0x141c0000, 0x141fffff).rw(FUNC(rs7000_state::pdma_r), FUNC(rs7000_state::pdma_w));   // SCSI PDMA

	// /CS6: eight 256 KB slots, 8-bit
	map(0x18000000, 0x1801ffff).ram().share("nvram");                                               // battery SRAM
	map(0x18040000, 0x1807ffff).rw(FUNC(rs7000_state::cs6_r<1>), FUNC(rs7000_state::cs6_w<1>));
	map(0x18080000, 0x180bffff).rw(FUNC(rs7000_state::smc_data_r), FUNC(rs7000_state::smc_data_w));   // SmartMedia data
	map(0x180c0000, 0x180fffff).r(FUNC(rs7000_state::cs6_r<3>)).w(FUNC(rs7000_state::smc_ctl_w));     // SmartMedia control
	map(0x18100000, 0x18100000).mirror(0x3ffff).r(FUNC(rs7000_state::sw_in_r));                    // key matrix columns
	map(0x18140000, 0x1817ffff).rw(FUNC(rs7000_state::cs6_r<5>), FUNC(rs7000_state::cs6_w<5>));    // AIEB expansion
	map(0x18180000, 0x181bffff).rw(FUNC(rs7000_state::cs6_r<6>), FUNC(rs7000_state::cs6_w<6>));
	map(0x181c0000, 0x181fffff).rw(FUNC(rs7000_state::cs6_r<7>), FUNC(rs7000_state::cs6_w<7>));

	// area 7: not used by the RS7000; port for the kernel replacement's exception stubs
	map(MAGIC, MAGIC + 0xf).w(FUNC(rs7000_state::magic_w));
	map(MAGIC + 0x10, MAGIC + 0x13).w(FUNC(rs7000_state::magic2_w));
}

// The RS7000 shows two SED1335 layers at once, combined EX-OR (reference/08-hardware.md 4.3): graphics at 0x0000
// (40 bytes per line, 6 dots per byte) and text at 0x0A00 (40 x 8 cells) drawn from the CG RAM at 0xF000
// (8 bytes per glyph). MAME's sed1330 renders either graphics or text, not both, so the panel is composed here.
u32 rs7000_state::screen_update(screen_device &screen, bitmap_ind16 &bitmap, const rectangle &cliprect)
{
	// direct pointer to the LCDC's display RAM (64 KB, mapped as plain RAM in lcdc_map)
	const u8 *v = static_cast<const u8 *>(m_lcdc->space(0).get_read_ptr(0));
	if (!v)
		return 0;
	for (int y = cliprect.min_y; y <= cliprect.max_y && y < 64; y++)
		for (int col = 0; col < 40; col++)
		{
			u8 g = v[0x0000 + y * 40 + col];
			u8 ch = v[0x0a00 + (y >> 3) * 40 + col];
			u8 t = v[0xf000 + ch * 8 + (y & 7)];
			u8 d = g ^ t;
			for (int x = 0; x < 6; x++)
			{
				int px = col * 6 + x;
				if (px >= cliprect.min_x && px <= cliprect.max_x)
					bitmap.pix(y, px) = BIT(d, 7 - x);
			}
		}
	return 0;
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
	// the core derives the peripheral clock from this value, not from the device clock: without it Pphi would be
	// 50 MHz (SH-4 default) and every TMU interrupt 2.5 times too fast. Clock mode 0: Pphi = 80 / 4 = 20 MHz
	m_maincpu->set_sh4_clock(80'000'000);
	m_maincpu->set_addrmap(AS_PROGRAM, &rs7000_state::map);

	NVRAM(config, "nvram", nvram_device::DEFAULT_ALL_0);
	SAMSUNG_K9F5608U0B(config, m_smc);   // SmartMedia card, 32 MB; blank (all 0xFF) until formatted

	// SCSI bus (rear connector). The RS7000 is ID 6 from the factory (SCSI SELF ID, Owner's Manual p.131 and 280),
	// its MOUNT ID is 5: a hard disk there (-hard image.hd, a raw or CHD image) and a CD-ROM on ID 4 (-cdrom image.iso).
	// Any MAME SCSI device can go on the free IDs (-scsi:N device).
	NSCSI_BUS(config, "scsi");
	for (int id = 0; id < 8; id++)
		if (id != 6)
			NSCSI_CONNECTOR(config, util::string_format("scsi:%d", id).c_str(), default_scsi_devices,
				id == 5 ? "harddisk" : id == 4 ? "cdrom" : nullptr);
	NSCSI_CONNECTOR(config, "scsi:6").option_set("spc", S1R72104).machine_config(
		[this](device_t *device) {
			auto &spc = downcast<s1r72104_device &>(*device);
			spc.drq_cb().set(*this, FUNC(rs7000_state::scsi_drq_w));
			spc.irq_cb().set(*this, FUNC(rs7000_state::scsi_irq_w));
		});

	BITBANGER(config, m_console, 0);   // SCI0 debug console (CN23), e.g. -bitb socket.127.0.0.1:7000
	MIDI_PORT(config, m_mdin);
	midiin_slot(*m_mdin);
	m_mdin->rxd_handler().set(FUNC(rs7000_state::midi_rx_w));
	for (int i = 0; i < 2; i++)
	{
		MIDI_PORT(config, m_mdout[i]);
		midiout_slot(*m_mdout[i]);
	}

	PALETTE(config, "palette", FUNC(rs7000_state::palette_init), 2);

	auto &screen = SCREEN(config, "screen").set_lcd();
	screen.set_refresh_hz(60);
	screen.set_screen_update(FUNC(rs7000_state::screen_update));
	screen.set_size(240, 64);
	screen.set_visarea(0, 240 - 1, 0, 64 - 1);
	screen.set_palette("palette");

	SED1330(config, m_lcdc, 8'000'000);   // clock to be checked in the schematic
	m_lcdc->set_screen("screen");
	m_lcdc->set_addrmap(0, &rs7000_state::lcdc_map);

	SPEAKER(config, "speaker", 2).front();
	SWP30(config, m_swp30);
	m_swp30->set_addrmap(AS_DATA, &rs7000_state::swp30_wave_map);
	m_swp30->add_route(0, "speaker", 1.0, 0);
	m_swp30->add_route(1, "speaker", 1.0, 1);
	// A/D input (PCM1800, IC084): the only device on MELI0 of the SWP30B (block diagram). The OSD maps it to an
	// audio input of the host; RS7K_ADC_WAV adds a WAV file (ssi_sample).
	auto &adin = MICROPHONE(config, "adin", 2).front();
	adin.add_route(0, m_swp30, 1.0, 0);
	adin.add_route(1, m_swp30, 1.0, 1);
	// AIEB2 outputs: AS1-AS6 then DIGITAL/OPTICAL OUT L/R, only mapped by the OSD on request (a sound card with
	// more channels). The firmware routes OUTPUT SEL through the SWP30 mixer with the table at 802dd9b6: AS1&2 =
	// mixer output 9, which comes back as MEG m22/m23 and goes out on MELO 4; AS3&4 = MELO 5, AS5&6 = MELO 6,
	// mono AS1-AS6 = one side of the pair. MELO 7 carries the stereo mix (checked in MAME: same signal as the DAC),
	// taken for the digital out. MAME's swp30 scales MELO by 1<<26 and the DACs by 1<<21 (m30-m33 >> 4, 1<<17):
	// MELO 7 comes out exactly 32 times lower than the DAC with the same signal, hence the gain 32 (the GAW
	// level shift of the board, 0/6/12/18 dB from the 25-bit word, is not applied). Silenced in machine_reset
	// when the board is not installed.
	auto &aieb = SPEAKER(config, "aieb", 8);
	for (int i = 0; i < 8; i++)
	{
		aieb.map_on_request_only(i);
		m_swp30->add_route(4 + 8 + i, "aieb", 32.0, i);   // swp30 outputs 4-19 = MELO 0-7 L/R
	}
}

void rs7000_state::swp30_wave_map(address_map &map)
{
	map(0x0000000, 0x1ffffff).r(FUNC(rs7000_state::swp30_wave_r));
}

static INPUT_PORTS_START( rs7000 )
	// key matrix: row = code / 8 (selected by a one-hot word at 0x14180000), column = bit (read at 0x18100000,
	// 1 = pressed). Names and codes: yamaha-rs7000 data/switch_codes.tsv. All keys can be reassigned (Tab menu).
	PORT_START("ROW0")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("KEY-BRD")   // 00
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("ARPEGG")   // 01
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("TRANSPS")   // 02
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("MUTE")   // 03
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("TR SEL")   // 04
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("A")   // 05
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("B")   // 06
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("C")   // 07
	PORT_START("ROW1")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("1")   // 08
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("2")   // 09
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("3")   // 0a
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("4")   // 0b
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("5")   // 0c
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("6")   // 0d
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("7")   // 0e
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("8")   // 0f
	PORT_START("ROW2")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("9")   // 10
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("10")   // 11
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("11")   // 12
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("12")   // 13
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("13")   // 14
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("14")   // 15
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("15")   // 16
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("16")   // 17
	PORT_START("ROW3")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("D")   // 18
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("E")   // 19
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("F")   // 1a
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("G")   // 1b
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("H")   // 1c
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("I")   // 1d
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("J")   // 1e
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("TAP")   // 1f
	PORT_START("ROW4")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<MEM>3")   // 20
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<MEM>4")   // 21
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<MEM>5")   // 22
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("EXIT") PORT_CODE(KEYCODE_BACKSPACE)   // 23
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("SAVE")   // 24
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("LOAD")   // 25
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("JOB") PORT_CODE(KEYCODE_P)   // 26
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("EDIT") PORT_CODE(KEYCODE_O)   // 27
	PORT_START("ROW5")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("STORE") PORT_CODE(KEYCODE_OPENBRACE)   // 28
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("SCENE")   // 29
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<MEM>1")   // 2a
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<MEM>2")   // 2b
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("VOICE E")   // 2c
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("EFFECT")   // 2d
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("SETUP")   // 2e
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("MASTER")   // 2f
	PORT_START("ROW6")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("OCT DWN") PORT_CODE(KEYCODE_MINUS)   // 30
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("OCT UP") PORT_CODE(KEYCODE_EQUALS)   // 31
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_UNUSED)   // 32: scanned, no switch
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_UNUSED)   // 33: scanned, no switch
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("GROOVE")   // 34
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("PLAY FX")   // 35
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("MIDI DL")   // 36
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("MIXER")   // 37
	PORT_START("ROW7")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("F1") PORT_CODE(KEYCODE_Z)   // 38
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("F2") PORT_CODE(KEYCODE_X)   // 39
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("F3") PORT_CODE(KEYCODE_C)   // 3a
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("F4") PORT_CODE(KEYCODE_V)   // 3b
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("PATTERN") PORT_CODE(KEYCODE_B)   // 3c
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("PATT CH") PORT_CODE(KEYCODE_N)   // 3d
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("SONG") PORT_CODE(KEYCODE_M)   // 3e
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("UTILITY") PORT_CODE(KEYCODE_COMMA)   // 3f
	PORT_START("ROW8")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("SHIFT") PORT_CODE(KEYCODE_LSHIFT)   // 40
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("REC") PORT_CODE(KEYCODE_BACKSLASH)   // 41
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<") PORT_CODE(KEYCODE_UP)   // 42
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("STOP") PORT_CODE(KEYCODE_ENTER)   // 43
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("PLAY") PORT_CODE(KEYCODE_SPACE)   // 44
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<<") PORT_CODE(KEYCODE_LEFT)   // 45
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME(">>") PORT_CODE(KEYCODE_RIGHT)   // 46
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_UNUSED)   // 47: scanned, no switch
	PORT_START("ROW9")   // 48-4f: MASTER EFFECT type selector (rotary switch), from the layout (m_effsel)
	PORT_BIT(0xff, IP_ACTIVE_HIGH, IPT_UNUSED)
	PORT_START("ROW10")
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("PORT TP")   // 50
	PORT_BIT(0x02, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("WAVE")   // 51
	PORT_BIT(0x04, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("<A/F/P>")   // 52
	PORT_BIT(0x08, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("SELECT")   // 53
	PORT_BIT(0x10, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("LOOP RM")   // 54
	PORT_BIT(0x20, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("SAMP ED")   // 55
	PORT_BIT(0x40, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("STANDBY")   // 56
	PORT_BIT(0x80, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("TYPE")   // 57

	PORT_START("PANEL")   // off-matrix switches
	PORT_BIT(0x01, IP_ACTIVE_HIGH, IPT_KEYPAD) PORT_NAME("EFFECT ON/OFF") PORT_CODE(KEYCODE_E)   // 58, PDDR bit 0

	PORT_START("CONFIG")
	PORT_CONFNAME(0x01, 0x01, "Idle task speedup")
	PORT_CONFSETTING(0x00, DEF_STR(Off))
	PORT_CONFSETTING(0x01, DEF_STR(On))
	PORT_CONFNAME(0x02, 0x02, "SmartMedia card")
	PORT_CONFSETTING(0x00, "Not inserted")
	PORT_CONFSETTING(0x02, "Inserted (32 MB)")
	PORT_CONFNAME(0x04, 0x00, "SmartMedia write protect")
	PORT_CONFSETTING(0x00, DEF_STR(Off))
	PORT_CONFSETTING(0x04, DEF_STR(On))
	PORT_CONFNAME(0x08, 0x08, "Preset phrases without style ROM")
	PORT_CONFSETTING(0x00, "Played from the ROM")
	PORT_CONFSETTING(0x08, "Empty tracks")
	PORT_CONFNAME(0x10, 0x10, "Virtual wave ROM without wave ROM dump")
	PORT_CONFSETTING(0x00, DEF_STR(Off))
	PORT_CONFSETTING(0x10, DEF_STR(On))
	PORT_CONFNAME(0x20, 0x20, "AIEB2 I/O expansion board")
	PORT_CONFSETTING(0x00, "Not installed")
	PORT_CONFSETTING(0x20, "Installed")
INPUT_PORTS_END

// Flash images rebuilt from the OS 1.22 update file 0532OS_.PGM by scripts/pgm2mame.py
// (16-bit words, little-endian as a programmer would read them). The kernel area is 0xff:
// a real dump of IC037 would replace rs7000_os122_ic037.bin.
ROM_START( rs7000 )
	ROM_REGION64_BE( 0x600000, "flash", ROMREGION_ERASEFF )
	ROM_LOAD16_WORD_SWAP( "rs7000_os122_ic037.bin", 0x000000, 0x200000, CRC(ee3e4a6b) SHA1(55196e4a99fc65f6e49f783b590c06e5473272fc) )
	ROM_LOAD16_WORD_SWAP( "rs7000_os122_ic079.bin", 0x200000, 0x200000, CRC(a347c07e) SHA1(f372a28366851244f89e2f27563c526ebe6a801b) )
	ROM_LOAD16_WORD_SWAP( "rs7000_ic093.bin",       0x400000, 0x200000, NO_DUMP )   // style ROM

	// wave ROMs: SWP30 words 0-0x3FFFFF, IC068 = bits 31-16, IC065 = bits 15-0 (16-bit little-endian files)
	ROM_REGION32_BE( 0x2000000, "swp30", ROMREGION_ERASE00 )
	ROM_LOAD32_WORD_SWAP( "rs7000_ic068.bin", 0, 0x800000, NO_DUMP )   // wave ROM H
	ROM_LOAD32_WORD_SWAP( "rs7000_ic065.bin", 2, 0x800000, NO_DUMP )   // wave ROM L
ROM_END

} // anonymous namespace

SYST( 2000, rs7000, 0, 0, rs7000, rs7000, rs7000_state, empty_init, "Yamaha", "RS7000 (OS 1.22)", MACHINE_IMPERFECT_SOUND | MACHINE_NOT_WORKING )
