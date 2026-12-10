// SPDX-License-Identifier: GPL-2.0
/* One-shot ARM fault injection for live frame-pool growth, without CMA pressure. */
#include <linux/kprobes.h>
#include <linux/module.h>
#include "../../vdec/vdec.h"

static unsigned int fail_at = 1;
module_param(fail_at, uint, 0400);
MODULE_PARM_DESC(fail_at, "Fail this allocation during same-geometry pool growth");

static unsigned int attempts, injected, retained_slots, premature_frees;
static unsigned long long retained_bytes;
module_param(attempts, uint, 0400);
module_param(injected, uint, 0400);
module_param(retained_slots, uint, 0400);
module_param(retained_bytes, ullong, 0400);
module_param(premature_frees, uint, 0400);

static struct amvdec_session *failed_session;

static int fail_growth(struct kprobe *probe, struct pt_regs *regs)
{
	struct amvdec_session *sess = (void *)regs->ARM_r0;
	struct amvdec_shadow *shadow = (void *)regs->ARM_r1;
	u32 count = sess->pool.state.count;
	unsigned long slot = (unsigned long)shadow;
	unsigned long first, end;

	/* Initial setup and the optional copy surface are never injected. */
	if (!count || count >= MESON8B_POOL_MAX || injected)
		return 0;
	first = (unsigned long)&sess->pool.slot[count];
	end = (unsigned long)&sess->pool.slot[MESON8B_POOL_MAX];
	if (slot < first || slot >= end || regs->ARM_r2 != sess->pool.slot[0].luma)
		return 0;
	if (++attempts != fail_at)
		return 0;
	retained_slots = count;
	retained_bytes = sess->core->pool_bytes;
	failed_session = sess;
	injected = 1;
	/* Return before the allocator runs: no successful allocation is hidden. */
	regs->ARM_r0 = -ENOMEM;
	regs->ARM_pc = regs->ARM_lr;
	return 1;
}

static int observe_free(struct kprobe *probe, struct pt_regs *regs)
{
	struct amvdec_session *sess = (void *)regs->ARM_r0;
	unsigned long slot = regs->ARM_r1;
	unsigned long first, end;

	if (!injected || sess != failed_session || sess->core->cur_sess != sess)
		return 0;
	first = (unsigned long)&sess->pool.slot[0];
	end = (unsigned long)&sess->pool.slot[retained_slots];
	if (slot >= first && slot < end)
		premature_frees++;
	return 0;
}

/* A post handler prevents optimization, which ignores pre-handler PC changes. */
static void keep_unoptimized(struct kprobe *probe, struct pt_regs *regs,
			     unsigned long flags)
{
}

static struct kprobe growth_probe = {
	.symbol_name = "meson_vdec:amvdec_shadow_alloc",
	.pre_handler = fail_growth,
	.post_handler = keep_unoptimized,
};

static struct kprobe free_probe = {
	.symbol_name = "meson_vdec:amvdec_shadow_free",
	.pre_handler = observe_free,
};

static int __init pool_test_init(void)
{
	int ret;

	if (!fail_at || fail_at > MESON8B_POOL_MAX)
		return -EINVAL;
	ret = register_kprobe(&free_probe);
	if (ret)
		return ret;
	ret = register_kprobe(&growth_probe);
	if (ret)
		unregister_kprobe(&free_probe);
	return ret;
}

static void __exit pool_test_exit(void)
{
	unregister_kprobe(&growth_probe);
	unregister_kprobe(&free_probe);
}

module_init(pool_test_init);
module_exit(pool_test_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("One-shot Meson8b frame-pool growth allocation failure test");
