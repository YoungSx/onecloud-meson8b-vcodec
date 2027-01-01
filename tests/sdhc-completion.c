/* SPDX-License-Identifier: GPL-2.0+ */
/* Exercise the original driver IRQs and 5.15 MMC block completion with mocks. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
typedef enum { IRQ_NONE, IRQ_HANDLED, IRQ_WAKE_THREAD } irqreturn_t;

struct device;
#define __iomem
#include "meson-mx-sdhc.h"

enum { BLK_STS_OK, BLK_STS_IOERR };
enum { MMC_BLK_READ, MMC_BLK_WRITE };
enum { MMC_RSP_136 = BIT(1), MMC_DATA_WRITE = BIT(8), MMC_DATA_READ = BIT(9) };
enum { MMC_RSP_PRESENT = BIT(0), MMC_RSP_CRC = BIT(2), MMC_RSP_BUSY = BIT(3) };
enum { MMC_MAX_RETRIES = 5, MMC_DATA_RETRIES = 2, MMC_NO_RETRIES = 6 };
enum { READ, WRITE, DMA_TO_DEVICE, DMA_FROM_DEVICE };
enum { MMC_STOP_TRANSMISSION = 12, SD_IO_RW_EXTENDED = 53 };
#define MESON_SDHC_MAX_BLK_SIZE 512
#define MESON_SDHC_WAIT_CMD_READY_SLEEP_US 1
#define MESON_SDHC_WAIT_CMD_READY_TIMEOUT_US 100000
#define CMD_ERRORS BIT(19)
#define RQF_QUIET BIT(0)
#define WARN_ON(expr) (expr)
#define dev_dbg(...) ((void)0)
#define dev_warn(...) ((void)0)
#define dev_err(...) ((void)0)
#define pr_err(...) ((void)0)

struct scatterlist { int unused; };
struct mmc_host { struct meson_mx_sdhc_host *private; };
struct mmc_data {
	struct scatterlist *sg;
	unsigned int sg_len, flags, blocks, blksz, bytes_xfered;
	int error;
};
struct mmc_command {
	struct mmc_data *data;
	int error;
	u32 resp[4];
	unsigned int flags, opcode, arg;
};
struct mmc_request {
	struct mmc_command *cmd;
	struct mmc_data *data;
};
struct regmap { u32 mask, status; bool sent; };
struct meson_mx_sdhc_data {
	bool hardware_flush_all_cmds;
	void (*set_pdma)(struct mmc_host *mmc);
	void (*wait_before_send)(struct mmc_host *mmc);
};
struct meson_mx_sdhc_host {
	struct mmc_host *mmc;
	struct mmc_request *mrq;
	struct mmc_command *cmd;
	const struct meson_mx_sdhc_data *platform;
	struct regmap *regmap;
	int error;
};
struct mmc_card { struct mmc_host *host; };
struct mmc_blk_request {
	struct mmc_data data;
	struct mmc_command sbc, cmd, stop;
};
struct mmc_queue_req { struct mmc_blk_request brq; unsigned int retries; };
struct mmc_queue {
	struct mmc_card *card;
	void *blkdata, *queue;
};
struct request {
	struct mmc_queue_req mqrq;
	unsigned int remaining, accepted, rq_flags, dir;
	bool retry;
	int final_status;
};

static struct scatterlist mapped_sg;
static bool mapped;
static unsigned int expected_dma_dir;
static unsigned int polls, failed_poll, map_attempts;
static bool fail_next_map;
static char events[48];
static size_t nevents;

static void event(char tag)
{
	assert(nevents < sizeof(events) - 1);
	events[nevents++] = tag;
	events[nevents] = '\0';
}

static struct mmc_host *mmc_dev(struct mmc_host *mmc)
{
	return mmc;
}

static struct meson_mx_sdhc_host *mmc_priv(struct mmc_host *mmc)
{
	return mmc->private;
}

static u32 poll_status(unsigned int reg)
{
	polls++;
	event('W');
	if (polls != failed_poll)
		return 0;
	return reg == MESON_SDHC_STAT ? MESON_SDHC_STAT_CMD_BUSY : MESON_SDHC_ESTA_11_13;
}

#define regmap_read_poll_timeout(map, reg, val, condition, delay, timeout) \
	((void)(map), (val) = poll_status(reg), (condition) ? 0 : -ETIMEDOUT)

static void regmap_read(struct regmap *map, unsigned int reg, u32 *value)
{
	if (reg == MESON_SDHC_ISTA)
		*value = map->status;
	else if (reg == MESON_SDHC_ICTL)
		*value = map->mask;
	else {
		assert(reg == MESON_SDHC_ARGU);
		*value = 0;
	}
}

static void regmap_write(struct regmap *map, unsigned int reg, u32 value)
{
	if (reg == MESON_SDHC_ICTL)
		map->mask = value;
	else if (reg == MESON_SDHC_ISTA)
		map->status &= ~value;
	else if (reg == MESON_SDHC_SEND) {
		assert(!map->sent);
		map->sent = true;
		event('S');
	}
}

static void regmap_update_bits(struct regmap *map, unsigned int reg, u32 mask, u32 value)
{
	if (reg == MESON_SDHC_PDMA &&
	    value == FIELD_PREP(MESON_SDHC_PDMA_RXFIFO_MANUAL_FLUSH, 2)) {
		assert(mask == value);
		event('F');
	}
}

static void meson_mx_sdhc_hw_reset(struct mmc_host *mmc)
{
	event('R');
}

static void meson_mx_sdhc_clear_fifo(struct mmc_host *mmc)
{
	event('C');
}

static unsigned int mmc_get_dma_dir(const struct mmc_data *data)
{
	return data->flags & MMC_DATA_WRITE ? DMA_TO_DEVICE : DMA_FROM_DEVICE;
}

static void set_pdma(struct mmc_host *mmc) {}

static u32 sg_dma_address(const struct scatterlist *sg)
{
	assert(mapped && sg == &mapped_sg);
	return 0x1000;
}

static int dma_map_sg(struct mmc_host *mmc, struct scatterlist *sg,
		     unsigned int sg_len, unsigned int direction)
{
	assert(!mapped && sg == &mapped_sg && sg_len == 1 && direction == expected_dma_dir);
	event('M');
	map_attempts++;
	if (fail_next_map) {
		fail_next_map = false;
		return 0;
	}
	mapped = true;
	return 1;
}

static void dma_unmap_sg(struct mmc_host *mmc, struct scatterlist *sg,
			unsigned int sg_len, unsigned int direction)
{
	assert(mapped && sg == &mapped_sg && sg_len == 1 && direction == expected_dma_dir);
	mapped = false;
	event('U');
}

static void mmc_request_done(struct mmc_host *mmc, struct mmc_request *mrq)
{
	assert(mrq != NULL);
	event('D');
}

static struct mmc_queue_req *req_to_mmc_queue_req(struct request *req) { return &req->mqrq; }
static unsigned int rq_data_dir(const struct request *req) { return req->dir; }
static void mmc_blk_eval_resp_error(struct mmc_blk_request *brq) {}
static bool mmc_card_sd(const struct mmc_card *card) { return false; }
static bool mmc_card_removed(const struct mmc_card *card) { return false; }
static bool mmc_host_is_spi(const struct mmc_host *host) { return false; }
static bool mmc_detect_card_removed(const struct mmc_host *host) { return false; }
static void mmc_retune_release(struct mmc_host *host) {}
static bool mmc_ready_for_data(u32 status) { return status == 0x900; }
static bool mmc_blk_status_error(const struct request *req, u32 status) { return false; }
static bool mmc_blk_cmd_started(const struct mmc_blk_request *brq) { return !brq->cmd.error; }
static unsigned int queue_physical_block_size(void *queue) { return 512; }
static int mmc_blk_reset(void *md, struct mmc_host *host, int type) { return 0; }
static int mmc_blk_card_busy(struct mmc_card *card, struct request *req) { return 0; }
static void mmc_blk_rw_reset_success(struct mmc_queue *mq, struct request *req) {}
static void mmc_blk_urgent_bkops(struct mmc_queue *mq, struct mmc_queue_req *mqrq) {}

static int __mmc_send_status(struct mmc_card *card, u32 *status, int retries)
{
	*status = 0x900;
	return 0;
}

static int mmc_blk_fix_state(struct mmc_card *card, struct request *req)
{
	assert(false);
	return -EIO;
}

static int mmc_sd_num_wr_blocks(struct mmc_card *card, u32 *blocks)
{
	assert(false);
	return -EIO;
}

static void mmc_blk_read_single(struct mmc_queue *mq, struct request *req)
{
	assert(false);
}

static unsigned int blk_rq_bytes(const struct request *req)
{
	return req->remaining;
}

static bool blk_update_request(struct request *req, int status, unsigned int bytes)
{
	assert(bytes <= req->remaining);
	if (status == BLK_STS_OK)
		req->accepted += bytes;
	req->remaining -= bytes;
	return req->remaining != 0;
}

static void blk_mq_requeue_request(struct request *req, bool front)
{
	req->retry = true;
}

static void __blk_mq_end_request(struct request *req, int status)
{
	req->final_status = status;
}

static void blk_mq_end_request(struct request *req, int status)
{
	__blk_mq_end_request(req, status);
}

#include "actual-functions.inc"

struct io_case {
	const char *name;
	u32 irq;
	int command_error, data_error;
	bool write, auto_flush, no_data, exhaust;
	unsigned int prior_bytes;
	unsigned int failed_poll;
	bool no_send, failed_after_flush, retry_dma_map;
	int host_error;
	u32 prior_rx_full[MMC_MAX_RETRIES];
};

static void complete_attempt(struct meson_mx_sdhc_host *host, struct mmc_request *mrq,
			     struct mmc_queue *queue, struct request *request, u32 irq)
{
	meson_mx_sdhc_request(host->mmc, mrq);
	if (host->regmap->sent) {
		host->regmap->status = irq;
		assert(meson_mx_sdhc_irq(0, host) == IRQ_WAKE_THREAD);
		assert(meson_mx_sdhc_irq_thread(0, host) == IRQ_HANDLED);
	}
	assert(!host->mrq && !host->cmd);
	if (mrq->data) {
		mmc_blk_mq_poll_completion(queue, request);
		mmc_blk_mq_complete_rq(queue, request);
	}
}

static bool run_case(const struct io_case *test)
{
	struct regmap registers = { 0 };
	const struct meson_mx_sdhc_data platform = {
		.hardware_flush_all_cmds = test->auto_flush,
		.set_pdma = set_pdma,
	};
	struct mmc_host mmc = { 0 };
	struct mmc_card card = { .host = &mmc };
	struct mmc_queue queue = { .card = &card };
	struct request request = {
		.mqrq.retries = test->exhaust ? MMC_MAX_RETRIES : 0,
		.remaining = 4096,
		.final_status = -1,
		.dir = test->write ? WRITE : READ,
	};
	struct mmc_blk_request *block = &request.mqrq.brq;
	struct mmc_data *data = test->no_data ? NULL : &block->data;
	struct mmc_request mrq = { .cmd = &block->cmd, .data = data };
	struct meson_mx_sdhc_host host = {
		.mmc = &mmc,
		.platform = &platform,
		.regmap = &registers,
		.error = test->host_error,
	};
	bool ok = !test->command_error && !test->data_error;
	bool flush = (data && ok && !test->auto_flush && !test->write) ||
		     test->failed_after_flush;
	unsigned int expected = data && ok ? 4096 : 0;
	unsigned int expected_attempts = data && !test->no_send ? 1 : 0;

	mmc.private = &host;
	block->cmd.data = data;
	block->cmd.opcode = test->no_data ? 13 : test->write ? 25 : 18;
	if (data) {
		data->sg = &mapped_sg;
		data->sg_len = 1;
		data->flags = test->write ? MMC_DATA_WRITE : MMC_DATA_READ;
		data->blocks = 8;
		data->blksz = 512;
		data->bytes_xfered = test->prior_bytes;
	}
	mapped = false;
	expected_dma_dir = test->write ? DMA_TO_DEVICE : DMA_FROM_DEVICE;
	polls = 0;
	map_attempts = 0;
	failed_poll = test->failed_poll;
	fail_next_map = test->retry_dma_map;
	nevents = 0;
	if (test->retry_dma_map) {
		meson_mx_sdhc_request(&mmc, &mrq);
		assert(block->cmd.error == -ENOMEM && !registers.sent && !mapped);
		assert(!host.cmd && !host.mrq);
		block->cmd.error = 0;
		expected_attempts++;
	}
	/* Keep the same block request and retry budget across CMD18 attempts. */
	for (unsigned int i = 0; i < MMC_MAX_RETRIES && test->prior_rx_full[i]; i++) {
		assert(data && block->cmd.opcode == 18 && !test->exhaust);
		assert(test->prior_rx_full[i] & MESON_SDHC_ISTA_RXFIFO_FULL);
		complete_attempt(&host, &mrq, &queue, &request, test->prior_rx_full[i]);
		if (!registers.sent || block->cmd.error != -EIO || data->error || data->bytes_xfered ||
		    mapped || !strchr(events, 'U') || strchr(events, 'F') ||
		    request.accepted || request.remaining != 4096 || !request.retry ||
		    request.mqrq.retries != i + 1 || request.final_status != -1) {
			printf("%-23s FAIL attempt=%u reported=%u accepted=%u order=%s\n",
			       test->name, i + 1, data->bytes_xfered, request.accepted, events);
			return false;
		}
		block->cmd.error = 0;
		registers.sent = false;
		request.retry = false;
		nevents = 0;
		expected_attempts++;
	}
	bool exhausted = request.mqrq.retries == MMC_MAX_RETRIES;
	complete_attempt(&host, &mrq, &queue, &request, test->irq);
	const char *unmap = strchr(events, 'U');
	const char *reset = strchr(events, 'R');
	bool passed = !mapped && request.accepted == expected &&
		      block->cmd.error == test->command_error &&
		      (!data || data->error == test->data_error) &&
		      (!data || data->bytes_xfered == expected) &&
		      registers.sent != test->no_send && map_attempts == expected_attempts &&
		      (unmap != NULL) == (data && !test->no_send) &&
		      (strchr(events, 'F') != NULL) == flush &&
		      (!reset || !unmap || reset < unmap) &&
		      request.retry == (data && !ok && !exhausted) &&
		      request.final_status ==
			      (data && ok ? BLK_STS_OK : exhausted ? BLK_STS_IOERR : -1);
	printf("%-23s %-4s cmd=%4d data=%4d reported=%4u accepted=%4u "
	       "mapped=%d retry=%d final=%d order=%s\n",
	       test->name, passed ? "PASS" : "FAIL", block->cmd.error,
	       block->data.error, block->data.bytes_xfered, request.accepted, mapped,
	       request.retry, request.final_status, events);
	return passed;
}

int main(void)
{
	const struct io_case cases[] = {
		{ "read_sw_flush", MESON_SDHC_ISTA_DATA_XFER_OK },
		{ "read_hw_flush", MESON_SDHC_ISTA_DMA_DONE, .auto_flush = true },
		{ "write", MESON_SDHC_ISTA_DMA_DONE, .write = true },
		{ "command_only", MESON_SDHC_ISTA_RESP_OK, .no_data = true },
		{ "rx_fifo_full", MESON_SDHC_ISTA_RXFIFO_FULL, .command_error = -EIO },
		{ "rx_full_and_done", MESON_SDHC_ISTA_RXFIFO_FULL | MESON_SDHC_ISTA_DATA_XFER_OK,
		  .command_error = -EIO },
		{ "rx_full_final_attempt", MESON_SDHC_ISTA_RXFIFO_FULL, .command_error = -EIO,
		  .exhaust = true },
		/* Observed ISTA sequences, including RXFIFO_FULL with DMA_DONE. */
		{ "rx_full_direct_retry", 0x0999, .prior_rx_full = { 0x1199 } },
		{ "rx_full_readahead_retry", 0x0999, .prior_rx_full = { 0x1119, 0x5119, 0x1999 } },
		/* Synthetic persistent failure through the last allowed retry. */
		{ "rx_full_retry_limit", 0x1999, .command_error = -EIO,
		  .prior_rx_full = { 0x1119, 0x5119, 0x1999, 0x1119, 0x5119 } },
		{ "tx_fifo_empty", MESON_SDHC_ISTA_TXFIFO_EMPTY, .command_error = -EIO, .write = true },
		{ "response_timeout", MESON_SDHC_ISTA_RESP_TIMEOUT, .command_error = -ETIMEDOUT },
		{ "response_crc", MESON_SDHC_ISTA_RESP_ERR_CRC, .command_error = -EILSEQ },
		{ "data_crc", MESON_SDHC_ISTA_DATA_ERR_CRC, .data_error = -EILSEQ },
		{ "data_timeout", MESON_SDHC_ISTA_DATA_TIMEOUT, .data_error = -ETIMEDOUT },
		{ "data_crc_stale_count", MESON_SDHC_ISTA_DATA_ERR_CRC, .data_error = -EILSEQ,
		  .prior_bytes = 4096 },
		{ "start_cmd_busy", MESON_SDHC_ISTA_DATA_XFER_OK, .failed_poll = 1,
		  .command_error = -ETIMEDOUT, .no_send = true, .prior_bytes = 4096 },
		{ "start_esta_busy", MESON_SDHC_ISTA_DATA_XFER_OK, .failed_poll = 2,
		  .command_error = -ETIMEDOUT, .no_send = true },
		{ "before_flush_cmd_busy", MESON_SDHC_ISTA_DATA_XFER_OK, .failed_poll = 3,
		  .command_error = -ETIMEDOUT },
		{ "before_flush_esta_busy", MESON_SDHC_ISTA_DATA_XFER_OK, .failed_poll = 4,
		  .command_error = -ETIMEDOUT },
		{ "after_flush_cmd_busy", MESON_SDHC_ISTA_DATA_XFER_OK, .failed_poll = 5,
		  .command_error = -ETIMEDOUT, .failed_after_flush = true },
		{ "after_flush_esta_busy", MESON_SDHC_ISTA_DATA_XFER_OK, .failed_poll = 6,
		  .command_error = -ETIMEDOUT, .failed_after_flush = true },
		{ "write_completion_busy", MESON_SDHC_ISTA_DMA_DONE, .failed_poll = 3,
		  .command_error = -ETIMEDOUT, .write = true },
		{ "retry_after_dma_map", MESON_SDHC_ISTA_DATA_XFER_OK, .retry_dma_map = true },
		{ "invalid_ios", MESON_SDHC_ISTA_DATA_XFER_OK, .host_error = -EINVAL,
		  .command_error = -EINVAL, .no_send = true, .prior_bytes = 4096 },
	};
	unsigned int failures = 0;

	for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++)
		failures += !run_case(&cases[i]);
	return failures != 0;
}
