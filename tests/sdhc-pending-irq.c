/* SPDX-License-Identifier: GPL-2.0+ */
/* Driver mocks are reused from sdhc-completion.c by the Python test. */
#include "driver-mocks.inc"
#include "actual-functions.inc"

static struct meson_mx_sdhc_host *active_host;
static bool inject_pending;
static unsigned int premature_irqs;

static void pending_after_enable(struct regmap *map, u32 value)
{
	/* A permitted preemption after the MMIO write and regmap unlock, before
	 * start_cmd executes its next register write. IRQF_ONESHOT does not stop
	 * the IRQ thread from preempting the request starter at this point.
	 */
	if (!inject_pending || !(map->status & value))
		return;
	inject_pending = false;
	premature_irqs++;
	event('I');
	assert(meson_mx_sdhc_irq(0, active_host) == IRQ_WAKE_THREAD);
	assert(meson_mx_sdhc_irq_thread(0, active_host) == IRQ_HANDLED);
}

static unsigned int count_event(char tag)
{
	unsigned int count = 0;

	for (size_t i = 0; i < nevents; i++)
		count += events[i] == tag;
	return count;
}

static bool pending_case(const char *name, u32 pending)
{
	struct regmap registers = { .status = pending };
	const struct meson_mx_sdhc_data platform = { .set_pdma = set_pdma };
	struct mmc_host mmc = { 0 };
	struct mmc_data data = {
		.sg = &mapped_sg, .sg_len = 1, .flags = MMC_DATA_READ,
		.blocks = 8, .blksz = 512,
	};
	struct mmc_command cmd = { .data = &data, .opcode = 18 };
	struct mmc_request request = { .cmd = &cmd, .data = &data };
	struct meson_mx_sdhc_host host = {
		.mmc = &mmc, .platform = &platform, .regmap = &registers,
	};
	bool passed;

	mmc.private = &host;
	active_host = &host;
	inject_pending = true;
	premature_irqs = polls = failed_poll = map_attempts = 0;
	expected_dma_dir = DMA_FROM_DEVICE;
	nevents = 0;
	mapped = fail_next_map = false;
	meson_mx_sdhc_request(&mmc, &request);
	passed = !premature_irqs && mapped && registers.sent &&
		host.mrq == &request && host.cmd == &cmd &&
		!count_event('D') && !count_event('U');
	if (passed) {
		registers.status = MESON_SDHC_ISTA_DATA_XFER_OK;
		assert(meson_mx_sdhc_irq(0, &host) == IRQ_WAKE_THREAD);
		assert(meson_mx_sdhc_irq_thread(0, &host) == IRQ_HANDLED);
		passed = !mapped && !host.cmd && !host.mrq && !cmd.error && !data.error &&
			data.bytes_xfered == 4096 && !registers.mask && !registers.status &&
			count_event('M') == 1 && count_event('S') == 1 &&
			count_event('U') == 1 && count_event('D') == 1 &&
			strchr(events, 'S') < strchr(events, 'U');
		/* A duplicate idle dispatch cannot unmap or complete a second time. */
		size_t saved = nevents;
		assert(meson_mx_sdhc_irq(0, &host) == IRQ_NONE);
		assert(meson_mx_sdhc_irq_thread(0, &host) == IRQ_HANDLED);
		passed = passed && saved == nevents;
	}
	printf("%s %s premature=%u reported=%u cmd=%d mapped=%d order=%s\n",
	       name, passed ? "PASS" : "FAIL", premature_irqs,
	       data.bytes_xfered, cmd.error, mapped, events);
	return passed;
}

int main(void)
{
	unsigned int failures;

	failures = !pending_case("pending_data_done", MESON_SDHC_ISTA_DATA_XFER_OK);
	failures += !pending_case("pending_response_timeout", MESON_SDHC_ISTA_RESP_TIMEOUT);
	return failures != 0;
}
