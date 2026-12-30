"""Reject VDEC1 rate changes that might propagate to a shared MPLL."""

import pathlib, subprocess, tempfile, unittest

ROOT = pathlib.Path(__file__).parents[1]


class VdecClockTests(unittest.TestCase):
    def test_only_exact_parent_division_changes(self):
        source = (ROOT / "vdec/vdec_1.c").read_text()
        start = source.index("static int vdec_1_set_rate(")
        end = source.index("static int vdec_1_start(", start)
        code = (
            r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#define VDEC_REVISION_MESON8B 0
#define dev_err(...) ((void)0)
struct clk {struct clk *parent;unsigned long rate;unsigned int id;};
struct platform {int revision;};
struct amvdec_core {struct platform *platform;struct clk *vdec_1_clk,*vdec_1_div_clk,*vdec_1_parent_clk,*hevc_parent_clk;void *dev;};
static int calls,parent_calls,parent_result,set_rate_result;
static unsigned long override_rate;
static struct clk *changed,*parent_wrapper,*override_parent;
static bool clk_is_match(const struct clk *a,const struct clk *b){return a&&b&&a->id==b->id;}
static struct clk *clk_get_parent(struct clk *c){return parent_wrapper&&c->parent&&c->parent->id==parent_wrapper->id?parent_wrapper:c->parent;}
static int clk_set_parent(struct clk *c,struct clk *p){assert(c&&p);parent_calls++;if(parent_result)return parent_result;c->parent=p;c->rate=p->rate;return 0;}
static unsigned long clk_get_rate(struct clk *c){return c->rate;}
static int clk_set_rate(struct clk *c,unsigned long rate){assert(c);calls++;changed=c;if(set_rate_result)return set_rate_result;c->rate=override_rate?override_rate:rate;if(override_parent&&c->parent)c->parent->parent=override_parent;return 0;}
"""
            + source[start:end]
            + r"""
int main(void){
	struct platform p={0};
	struct clk div7={.rate=364285714,.id=7},div5={.rate=510000000,.id=5},div5_alias={.rate=510000000,.id=5},mpll={.rate=510000000,.id=9};
	struct clk selector={.rate=637500000},divider={.parent=&selector},gate={.parent=&divider},output={.parent=&gate};
	struct amvdec_core core={.platform=&p,.vdec_1_clk=&output,.vdec_1_div_clk=&divider,.vdec_1_parent_clk=&div7,.hevc_parent_clk=&div5};

	/* 255 MHz selects fixed fclk_div5 (hevc_parent_clk) and tolerates CCF wrapper handles. */
	parent_wrapper=&div5_alias;
	assert(!vdec_1_set_rate(&core,255000000));
	assert(calls==1 && changed==&divider && parent_calls==1 && selector.parent==&div5 && divider.rate==255000000);
	parent_wrapper=NULL;

	/* 182.14 MHz still falls back to fixed fclk_div7 (vdec_1_parent_clk). */
	assert(!vdec_1_set_rate(&core,182142857));
	assert(calls==2 && changed==&divider && parent_calls==2 && selector.parent==&div7 && divider.rate==182142857);

	/* Unmatched or zero rates are rejected without touching selector or divider. */
	assert(vdec_1_set_rate(&core,300000000)==-EINVAL && calls==2 && parent_calls==2);
	assert(vdec_1_set_rate(&core,0)==-EINVAL && calls==2 && parent_calls==2);

	/* Missing hevc_parent_clk rejects 255 MHz; missing divider rejects anything. */
	core.hevc_parent_clk=NULL;
	assert(vdec_1_set_rate(&core,255000000)==-EINVAL && calls==2 && parent_calls==2);
	core.hevc_parent_clk=&div5;
	core.vdec_1_div_clk=NULL;
	assert(vdec_1_set_rate(&core,255000000)==-EINVAL && calls==2 && parent_calls==2);
	core.vdec_1_div_clk=&divider;

	/* Parent/rate errors and post-change mismatches fail loudly. */
	parent_result=-EIO;
	assert(vdec_1_set_rate(&core,255000000)==-EIO && calls==2);
	parent_result=0;
	set_rate_result=-EIO;
	assert(vdec_1_set_rate(&core,255000000)==-EIO && calls==3);
	set_rate_result=0;
	override_rate=254000000;
	assert(vdec_1_set_rate(&core,255000000)==-EIO && calls==4);
	override_rate=0;
	override_parent=&mpll;
	assert(vdec_1_set_rate(&core,255000000)==-EIO && calls==5);
	override_parent=NULL;

	/* Non-Meson8b keeps direct clk_set_rate on vdec_1_clk. */
	p.revision=1;
	assert(!vdec_1_set_rate(&core,666666666) && changed==&output && calls==6);
	return 0;
}
"""
        )
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d)
            (p / "test.c").write_text(code)
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-fsanitize=address,undefined",
                    "-fno-pie",
                    "-no-pie",
                    str(p / "test.c"),
                    "-o",
                    str(p / "test"),
                ],
                check=True,
            )
            subprocess.run([str(p / "test")], check=True)
