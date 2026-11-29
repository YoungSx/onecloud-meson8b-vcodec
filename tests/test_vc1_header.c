// SPDX-License-Identifier: GPL-2.0
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#include "../vdec/vc1-header.h"
int main(void)
{
 struct vc1_sequence state={0};bool skipped;
 const u8 skip[]={0,0,1,0x0d,0xf2};
 assert(vc1_input_picture(&state,skip,sizeof(skip),&skipped)==-EINVAL);
 u8 packet[]={0,0,1,0x0f,0xc2,0,0,0,0,0,0,0,1,0x0d,0xf2};
 for(u32 n=0;n<10;n++){state=(struct vc1_sequence){0};assert(vc1_input_picture(&state,packet,n,&skipped)==-EINVAL);}
 assert(!vc1_input_picture(&state,packet,sizeof(packet),&skipped)&&skipped);
 const u8 p[]={0,0,1,0x0d,0};const u8 b[]={0,0,1,0x0d,0x80};
 assert(!vc1_input_picture(&state,p,sizeof(p),&skipped)&&!skipped);
 assert(!vc1_input_picture(&state,skip,sizeof(skip),&skipped)&&skipped);
 assert(!vc1_input_picture(&state,b,sizeof(b),&skipped)&&!skipped);
 assert(!vc1_input_picture(&state,skip,sizeof(skip),&skipped)&&skipped);
 state.nonreference=false;state.tfcntr=true;
 assert(vc1_input_picture(&state,skip,sizeof(skip),&skipped)==-EINVAL);
 const u8 longskip[]={0,0,1,0x0d,0xf2,0};
 assert(!vc1_input_picture(&state,longskip,sizeof(longskip),&skipped)&&skipped);
 state.tfcntr=false;state.interlace=true;
 const u8 progressive[]={0,0,1,0x0d,0x79};
 assert(!vc1_input_picture(&state,progressive,sizeof(progressive),&skipped)&&skipped);
 assert(state.order==VC1_PROGRESSIVE);
 const u8 frame_b[]={0,0,1,0x0d,0xa0};
 assert(!vc1_input_picture(&state,frame_b,sizeof(frame_b),&skipped)&&!skipped);
 assert(state.nonreference&&state.order==VC1_TOP_FIRST);
 state.broadcast=true;state.tfcntr=true;
 const u8 field_b[]={0,0,1,0x0d,0xe0,0};
 assert(vc1_input_picture(&state,field_b,sizeof(field_b)-1,&skipped)==-EINVAL);
 assert(!vc1_input_picture(&state,field_b,sizeof(field_b),&skipped)&&!skipped);
 assert(state.nonreference&&state.order==VC1_BOTTOM_FIRST);
 const u8 panscan[]={0,0,1,0x0e,0x20,0,0,0,1,0x0d,0};
 assert(vc1_input_picture(&state,panscan,sizeof(panscan),&skipped)==-EOPNOTSUPP);
 assert(vc1_input_picture(&state,NULL,10,&skipped)==-EINVAL);
 /* Emulation prevention changes byte positions; flags use unescaped bits. */
 const u8 escaped[]={0,0,1,0x0f,0xc2,0,0,3,0,0,0,0,0,1,0x0d,0xf2};
 state=(struct vc1_sequence){0};assert(!vc1_input_picture(&state,escaped,sizeof(escaped),&skipped)&&skipped&&!state.interlace);
 return 0;
}
