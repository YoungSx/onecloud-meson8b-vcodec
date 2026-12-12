// SPDX-License-Identifier: GPL-2.0+
int main(void)
{
	struct amvdec_codec_ops ops = {quiesce};
	struct format fmt = {&ops};
	struct amvdec_core core = {0};
	struct amvdec_session s = {.core = &core,
				   .fmt_out = &fmt,
				   .priv = malloc(1),
				   .recycle_thread = (void *)1,
				   .vififo_vaddr = malloc(4096),
				   .vififo_size = 4096,
				   .vififo_paddr = 0x1000,
				   .last_offset = 77,
				   .wrap_count = 3,
				   .dpb_size = 7,
				   .esparser_queued_bufs = 12,
				   .stop_requested = true,
				   .should_stop = 1};
	core.cur_sess = &s;
	assert(!vdec_restart_after_eos(&s) && s.priv && s.session_generation == 1 &&
	       !s.recycle_paused && !irq_off && wakes == 1);
	power_result = -ENOMEM;
	assert(vdec_restart_after_eos(&s) == -ENOMEM && !s.priv && !core.cur_sess &&
	       s.status == STATUS_STOPPED && !irq_off && wakes == 1 && threads == 1 &&
	       fifo_frees == 1 && !s.vififo_vaddr && !s.recycle_thread);
	return 0;
}
