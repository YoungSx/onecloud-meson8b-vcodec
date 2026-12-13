/* SPDX-License-Identifier: GPL-2.0+ */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "codec_mvc.h"

/* Proposed representation tested locally; no production MVC ABI. */
static int mvc_pack_nv12m(u8 *y, u32 y_size, u8 *uv, u32 uv_size, u32 stride,
		  const u8 *view[MVC_VIEWS], u32 view_size, u32 width, u32 height)
{
	u32 row, col, eye, luma;

	if (!y || !uv || !view || !view[0] || !view[1] || !width || !height ||
	    width > 1920 || height > 1088 || (width | height) & 1 || stride < width * 2 ||
	    stride > UINT_MAX / height)
		return -EINVAL;
	luma = width * height;
	if (view_size < luma + luma / 2 || y_size < stride * height ||
	    uv_size < stride * (height / 2))
		return -ENOSPC;
	for (row = 0; row < height; row++)
		for (eye = 0; eye < MVC_VIEWS; eye++)
			__builtin_memcpy(y + row * stride + eye * width,
					 view[eye] + row * width, width);
	for (row = 0; row < height / 2; row++)
		for (eye = 0; eye < MVC_VIEWS; eye++)
			for (col = 0; col < width / 2; col++) {
				uv[row * stride + eye * width + 2 * col] =
					view[eye][luma + row * (width / 2) + col];
				uv[row * stride + eye * width + 2 * col + 1] =
					view[eye][luma + luma / 4 + row * (width / 2) + col];
			}
	return 0;
}

static void lifecycle(void)
{
	struct mvc_pairs q, before;
	struct mvc_pair out;
	u32 word;
	assert(!mvc_pairs_init(&q,20));
	assert(!mvc_pairs_display(&q,(1u<<6)|19,4,1,333,false,999));
	assert(mvc_pairs_take(&q,&out)==-EAGAIN);
	before=q;
	assert(mvc_pairs_seal(&q)==-EINVAL && !memcmp(&q,&before,sizeof(q)));
	assert(mvc_pairs_display(&q,19,4,1,0,false,0)==-EINVAL);
	assert(!mvc_pairs_display(&q,19,4,1,0,true,0));
	assert(q.count==1 && q.occupied[0]==(1u<<19) && q.occupied[1]==(1u<<19));
	assert(mvc_pairs_display(&q,18,4,1,0,true,0)==-EALREADY);
	assert(!mvc_pairs_take(&q,&out) && out.timestamp==0 && out.stream_offset==0);
	assert(out.present==3 && out.slot[0]==19 && out.slot[1]==19);
	assert(mvc_pairs_take(&q,&out)==-EAGAIN);
	assert(!mvc_pairs_release(&q,out.serial));
	assert(mvc_pairs_release(&q,out.serial)==-EINVAL);
	assert(mvc_pairs_seal(&q)==-EAGAIN && q.sealed);
	assert(mvc_pairs_display(&q,18,6,1,0,true,0)==-EPIPE);
	assert(!mvc_pairs_recycle(&q,&word) && word==20);
	assert(mvc_pairs_recycle(&q,&word)==-EBUSY);
	before=q;
	assert(mvc_pairs_acknowledge(&q,20)==-EBUSY && !memcmp(&q,&before,sizeof(q)));
	assert(!mvc_pairs_acknowledge(&q,0) && !q.occupied[0] && q.occupied[1]);
	assert(!mvc_pairs_recycle(&q,&word) && word==276);
	assert(!mvc_pairs_acknowledge(&q,0) && !q.count && !q.occupied[1]);
	assert(!mvc_pairs_seal(&q));
	assert(mvc_pairs_acknowledge(&q,0)==-EINVAL);
	assert(mvc_pairs_cancel(&q)==0 && !q.sealed);
	/* The same POC in another epoch never pairs across an IDR/reset boundary. */
	assert(!mvc_pairs_display(&q,1,0,1,0,true,100));
	assert(!mvc_pairs_display(&q,65,0,2,0,false,0));
	assert(q.count==2 && mvc_pairs_take(&q,&out)==-EAGAIN);
	assert(mvc_pairs_cancel(&q)==2 && !q.count && !q.occupied[0] && !q.occupied[1]);
	/* No modulus aliasing, no dropping, no slot reuse before its own ACK. */
	for(u32 bad=20;bad<64;bad++) assert(mvc_pairs_display(&q,bad,0,0,0,true,0)==-EINVAL);
	assert(mvc_pairs_display(&q,128,0,0,0,true,0)==-EINVAL);
	assert(mvc_pairs_display(&q,256,0,0,0,true,0)==-EINVAL);
	assert(mvc_pairs_display(&q,512,0,0,0,true,0)==-EINVAL);
	for(u32 i=0;i<20;i++) {
		assert(!mvc_pairs_display(&q,i,2*i,1,i,true,999-i));
		assert(!mvc_pairs_display(&q,64|i,2*i,1,0,false,0));
	}
	assert(q.count==20);
	assert(mvc_pairs_display(&q,0,99,1,0,true,0)==-EBUSY);
	for(u32 i=0;i<20;i++) {
		assert(!mvc_pairs_take(&q,&out) && out.poc==(s32)(2*i) && out.timestamp==999-i);
		assert(!mvc_pairs_release(&q,out.serial));
		assert(!mvc_pairs_recycle(&q,&word) && word==i+1);
		assert(!mvc_pairs_acknowledge(&q,0));
		assert(!mvc_pairs_recycle(&q,&word) && word==257+i);
		assert(!mvc_pairs_acknowledge(&q,0));
	}
	assert(!mvc_pairs_seal(&q));
}

static void geometry(void)
{
	struct mvc_geometry g,before;
	assert(!mvc_geometry_parse((41u<<24)|(4u<<16)|(120u<<8)|68,0,&g));
	assert(g.total_bytes==69085184 && g.decode_slots==5 && g.total_slots==9);
	assert(!mvc_geometry_parse((41u<<24)|(4u<<16)|(20u<<8)|15,5*65536*3/2,&g));
	assert(g.total_bytes<64*1024*1024 && g.total_slots==20);
	before=g;
	assert(mvc_geometry_parse((41u<<24)|(4u<<16)|(120u<<8),0,&g)==-EINVAL);
	assert(!memcmp(&before,&g,sizeof(g)));
	assert(mvc_geometry_parse((41u<<24)|(17u<<16)|(20u<<8)|15,0,&g)==-EINVAL);
	assert(mvc_geometry_parse((255u<<24)|(20u<<8)|15,0,&g)==-EOPNOTSUPP);
	assert(mvc_geometry_parse((41u<<24)|(4u<<16)|(20u<<8)|15,UINT_MAX,&g)==-ERANGE);
	struct mvc_geometry views[2];u32 total=0;
	assert(!mvc_geometry_parse((13u<<24)|(7u<<16)|(20u<<8)|15,0,&views[0]));
	views[1]=views[0];
	assert(views[0].total_slots==12);
	assert(!mvc_s805_resource_gate(views,5*294912,64*1024*1024,&total));
	assert(total==9764864);
	assert(mvc_s805_resource_gate(views,5*294912,total-1,&total)==-ENOMEM);
	assert(!mvc_geometry_parse((41u<<24)|(4u<<16)|(20u<<8)|15,0,&views[0]));
	views[1]=views[0];
	assert(mvc_s805_resource_gate(views,0,64*1024*1024,&total)==-EOPNOTSUPP);
	assert(!mvc_geometry_parse((41u<<24)|(4u<<16)|(120u<<8)|68,0,&views[0]));
	views[1]=views[0];
	assert(mvc_s805_resource_gate(views,0,64*1024*1024,&total)==-ENOMEM);
}

static void cancelled_release_identity(void)
{
	struct mvc_pairs q, before;
	struct mvc_pair out;
	u64 stale;

	assert(!mvc_pairs_init(&q, 2));
	assert(!mvc_pairs_display(&q, 0, 0, 1, 0, true, 100));
	assert(!mvc_pairs_display(&q, 64, 0, 1, 0, false, 0));
	assert(!mvc_pairs_take(&q, &out));
	stale = out.serial;
	assert(mvc_pairs_cancel(&q) == 1);
	assert(!mvc_pairs_display(&q, 0, 0, 2, 0, true, 200));
	assert(!mvc_pairs_display(&q, 64, 0, 2, 0, false, 0));
	assert(!mvc_pairs_take(&q, &out) && out.serial > stale && out.timestamp == 200);
	before = q;
	assert(mvc_pairs_release(&q, stale) == -ENOENT);
	assert(!memcmp(&q, &before, sizeof(q)));
	assert(!mvc_pairs_release(&q, out.serial));
	assert(mvc_pairs_cancel(&q) == 1);
	q.serial = UINT64_MAX;
	assert(!mvc_pairs_cancel(&q));
	before = q;
	assert(mvc_pairs_display(&q, 0, 0, 3, 0, true, 0) == -ERANGE);
	assert(!memcmp(&q, &before, sizeof(q)));
}

static void dependent_parameter_identity(void)
{
	static const u8 nal[] = { 0x74, 0x40, 0x00, 0x41, 0xb8, 0x00 };
	struct h264_order_parameters *parameters = calloc(1, sizeof(*parameters));
	struct mvc_sps subset;
	struct h264_order_picture picture, before;
	u32 view = 99;

	assert(parameters);
	parameters->pps[0] = (struct h264_order_pps) {
		.id = 0, .sps = 0, .refs = { 1, 1 }, .valid = true,
	};
	parameters->sps[0] = (struct h264_order_sps) {
		.id = 0, .valid = true, .frame_only = true, .width = 320, .height = 240,
		.poc = { .log_frame = 4, .log_poc = 4 },
	};
	subset = (struct mvc_sps) {
		.valid = true, .view_id = { 0, 1 }, .base = parameters->sps[0],
	};
	assert(mvc_slice_parse(parameters, &subset, nal, sizeof(nal), &picture, &view) == 1);
	assert(view == 1 && picture.sps == 0);
	before = picture;
	subset.base.id = 1;
	view = 99;
	assert(mvc_slice_parse(parameters, &subset, nal, sizeof(nal), &picture, &view) == -EINVAL);
	assert(view == 99 && !memcmp(&picture, &before, sizeof(picture)));
	subset.base = parameters->sps[0];
	subset.base.width = 640;
	subset.base.poc.log_frame = 8;
	assert(mvc_slice_parse(parameters, &subset, nal, sizeof(nal), &picture, &view) == -EINVAL);
	assert(view == 99 && !memcmp(&picture, &before, sizeof(picture)));
	free(parameters);
}

static void extensions(void)
{
	struct mvc_extension e,before;
	u8 nal[]={0x74,0x40,0x00,0x4f};
	assert(!mvc_extension_parse(nal,sizeof(nal),&e));
	assert(e.view_id==1 && e.non_idr && e.anchor && e.inter_view && e.temporal_id==1);
	before=e;
	for(u32 n=1;n<4;n++)assert(mvc_extension_parse(nal,n,&e)==-ENODATA);
	assert(!memcmp(&before,&e,sizeof(e)));
	nal[1]|=0x80;assert(mvc_extension_parse(nal,4,&e)==-EOPNOTSUPP);
	nal[1]&=0x7f;nal[3]&=0xfe;assert(mvc_extension_parse(nal,4,&e)==-EINVAL);
	u8 modify[]={0x96,0x40}; /* flag=1, op=4, diff=0, end=3 */
	struct h264_order_bits b={.data=modify,.size=sizeof(modify)};
	assert(!h264_order_modifications_mode(&b,true));
	b=(struct h264_order_bits){.data=modify,.size=sizeof(modify)};
	assert(h264_order_modifications(&b)==-EINVAL);
}

static void packing(void)
{
	u8 a[]={1,2,3,4,5,6}, b[]={7,8,9,10,11,12};
	const u8 *views[]={a,b};u8 y[12],uv[6];
	memset(y,0x55,sizeof(y));memset(uv,0x55,sizeof(uv));
	assert(!mvc_pack_nv12m(y,12,uv,6,6,views,6,2,2));
	u8 ey[]={1,2,7,8,0x55,0x55,3,4,9,10,0x55,0x55};
	u8 euv[]={5,6,11,12,0x55,0x55};
	assert(!memcmp(y,ey,sizeof(y))&&!memcmp(uv,euv,sizeof(uv)));
	assert(mvc_pack_nv12m(y,11,uv,6,6,views,6,2,2)==-ENOSPC);
	assert(mvc_pack_nv12m(y,12,uv,6,6,views,5,2,2)==-ENOSPC);
	assert(mvc_pack_nv12m(y,12,uv,6,6,views,6,3,2)==-EINVAL);
}

int main(void) {lifecycle();geometry();cancelled_release_identity();dependent_parameter_identity();extensions();packing();puts("MVC real C functions: lifecycle, geometry, extensions, packing passed");return 0;}
