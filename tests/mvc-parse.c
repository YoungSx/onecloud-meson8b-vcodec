/* SPDX-License-Identifier: GPL-2.0+ */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "codec_mvc.h"

static u32 start(const u8 *data,u32 size,u32 from,u32 *prefix)
{
	for(u32 i=from;i+3<=size;i++) {
		if(data[i]||data[i+1])continue;
		if(data[i+2]==1){*prefix=3;return i;}
		if(i+4<=size&&!data[i+2]&&data[i+3]==1){*prefix=4;return i;}
	}
	return size;
}

int main(int argc,char **argv)
{
	assert(argc==2);
	FILE*f=fopen(argv[1],"rb");assert(f);
	assert(!fseek(f,0,SEEK_END));long len=ftell(f);assert(len>0&&len<16*1024*1024);
	rewind(f);u8 *data=malloc(len);assert(data&&fread(data,1,len,f)==(size_t)len);fclose(f);
	struct h264_order_parameters *parameters=calloc(1,sizeof(*parameters));
	struct mvc_sps *subset=calloc(1,sizeof(*subset));
	struct h264_order_sps *scratch=calloc(1,sizeof(*scratch));
	struct h264_poc_history history[2]={0};
	struct h264_order_picture last[2]={0};bool have_last[2]={false};
	u32 counts[2]={0},prefix=0,pos=start(data,len,0,&prefix),subsets=0,nals=0;
	assert(parameters&&subset&&scratch);
	while(pos<(u32)len) {
		u32 begin=pos+prefix,nextprefix=0,end=start(data,len,begin,&nextprefix);
		u32 size=end-begin;while(size&&data[begin+size-1]==0)size--;
		if(!size){fprintf(stderr,"empty NAL\n");return 1;}
		const u8 *nal=data+begin;u32 type=nal[0]&31;nals++;
		struct h264_order_picture picture;
		int ret=0;
		if(type==15) {
			ret=mvc_subset_sps_parse(nal,size,subset);
			if(!ret) {
				parameters->sps[subset->base.id]=subset->base;subsets++;
				fprintf(stderr,"subset sps=%u profile=%u level=%u views=%u,%u size=%ux%u refs=%u anchor=%u,%u nonanchor=%u,%u\n",
				 subset->base.id,subset->profile,subset->level,subset->view_id[0],subset->view_id[1],
				 subset->base.width,subset->base.height,subset->base.refs,
				 subset->reference_mask[1][0][0],subset->reference_mask[1][0][1],
				 subset->reference_mask[1][1][0],subset->reference_mask[1][1][1]);
			}
		} else if(type==7||type==8) {
			ret=h264_order_nal(parameters,nal,size,&picture,scratch);
		} else if(type==1||type==5||type==20) {
			u32 view;
			ret=mvc_slice_parse(parameters,subset,nal,size,&picture,&view);
			if(ret==1) {
				ret=0;
				if(!have_last[view]||!h264_order_same_picture(&last[view],&picture)) {
					struct h264_poc_result poc;
					ret=h264_poc_advance(&parameters->sps[picture.sps].poc,&picture.poc,
					 picture.idr,picture.mmco5,&history[view],&poc);
					if(!ret) {
						counts[view]++;last[view]=picture;have_last[view]=true;
						printf("%u %u %d %u %u\n",view,picture.poc.frame_num,poc.picture,picture.pps,picture.sps);
					}
				}
			}
		}
		if(ret<0){fprintf(stderr,"NAL type=%u offset=%u size=%u failed=%d\n",type,begin,size,ret);return 1;}
		pos=end;prefix=nextprefix;
	}
	fprintf(stderr,"nals=%u subsets=%u pictures=%u,%u\n",nals,subsets,counts[0],counts[1]);
	free(data);free(parameters);free(subset);free(scratch);return 0;
}
