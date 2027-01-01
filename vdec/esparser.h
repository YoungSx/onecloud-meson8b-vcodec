/* SPDX-License-Identifier: GPL-2.0+ */
/*
 * Copyright (C) 2018 BayLibre, SAS
 * Author: Maxime Jourdan <mjourdan@baylibre.com>
 */

#ifndef __MESON_VDEC_ESPARSER_H_
#define __MESON_VDEC_ESPARSER_H_

#include <linux/platform_device.h>

#include "vdec.h"

int esparser_init(struct platform_device *pdev, struct amvdec_core *core);
int esparser_power_up(struct amvdec_session *sess);
void esparser_free_staging(struct amvdec_session *sess);
u32 esparser_peek_offset(struct amvdec_session *sess);

/**
 * esparser_queue_eos() - write End Of Stream sequence to the ESPARSER
 *
 * @core vdec core struct
 */
int esparser_queue_eos(struct amvdec_core *core, const u8 *data, u32 len);
/* STOP only, after esparser_wait_idle() and while holding sess->lock. */
int esparser_drain_locked(struct amvdec_session *sess, const u8 *data, u32 len);

/**
 * esparser_queue_all_src() - work handler that writes as many src buffers
 * as possible to the ESPARSER
 */
void esparser_queue_all(struct amvdec_session *sess);
void esparser_queue_all_src(struct work_struct *work);

/* Called with sess->lock held so esparser_queue_all() cannot start a new buffer. */
static inline void esparser_wait_idle(struct amvdec_session *sess)
{
	wait_event(sess->input_wq, !READ_ONCE(sess->input_active));
	smp_rmb();
}

#define ESPARSER_MIN_PACKET_SIZE SZ_4K
#define ESPARSER_INTERNAL_FIFO_SIZE (6 * 1024)

#endif
