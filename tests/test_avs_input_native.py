"""Native AVS AU admission: byte ownership, sequence state and malformed input."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#include "avs-input.h"

/* Sequence prefix shared with the existing JiZhun AU tool tests. The small
 * picture bodies exercise admission; they are not a decoder pixel fixture.
 */
static const u8 sequence[] = {
 0,0,1,0xb0,0x20,0x20,0x82,0xc0,0x09,0x02,0x45,0x43,0xa9,0x88,0,0x60,0x02
};
static const u8 ipicture[] = {0,0,1,0xb3,0xff,0xff,0};
static const u8 ppicture[] = {0,0,1,0xb6,0xff,0xff,0x40};
static const u8 bpicture[] = {0,0,1,0xb6,0xff,0xff,0x80};
static const u8 endcode[] = {0,0,1,0xb1};
static const u8 slice[] = {0,0,1,0,0xaa};

static void put_bits(u8 *bytes,unsigned bit,unsigned count,u32 value)
{
 for(unsigned i=0;i<count;i++){
  unsigned at=bit+i,mask=1u<<(7-at%8);
  bytes[at/8]=(u8)((bytes[at/8]&~mask)|(((value>>(count-i-1))&1)*mask));
 }
}

static void sequence_fields(void)
{
 struct avs_sequence expected={0},actual;
 assert(!avs_sequence_parse(sequence+4,sizeof(sequence)-4,&expected));
 assert(expected.width==352&&expected.height==288&&expected.progressive&&expected.low_delay);
 assert(expected.aspect==1&&expected.frame_rate==5&&expected.active);
 for(u32 length=0;length<12;length++){
  memset(&actual,0x5a,sizeof(actual));struct avs_sequence before=actual;
  assert(avs_sequence_parse(sequence+4,length,&actual)==-EINVAL);
  assert(!memcmp(&actual,&before,sizeof(actual)));
 }
 assert(avs_sequence_parse(NULL,12,&actual)==-EINVAL);
 assert(avs_sequence_parse(sequence+4,sizeof(sequence)-4,NULL)==-EINVAL);
 static const struct {unsigned bit,count;u32 value;int error;} cases[]={
  {0,8,0x48,-EINVAL},{17,14,0,-EINVAL},{31,14,0,-EINVAL},
  {45,2,2,-EINVAL},{47,3,2,-EINVAL},{54,4,0,-EINVAL},{54,4,14,-EINVAL},
  {76,1,0,-EINVAL},{17,14,1922,-EOPNOTSUPP},{31,14,1090,-EOPNOTSUPP},
  {17,14,353,-EOPNOTSUPP},{31,14,289,-EOPNOTSUPP}
 };
 for(unsigned i=0;i<sizeof(cases)/sizeof(*cases);i++){
  u8 bytes[13];memcpy(bytes,sequence+4,sizeof(bytes));
  put_bits(bytes,cases[i].bit,cases[i].count,cases[i].value);
  actual=expected;struct avs_sequence before=actual;
  assert(avs_sequence_parse(bytes,sizeof(bytes),&actual)==cases[i].error);
  assert(!memcmp(&actual,&before,sizeof(actual)));
 }
 u8 field[13];memcpy(field,sequence+4,sizeof(field));put_bits(field,16,1,0);
 assert(!avs_sequence_parse(field,sizeof(field),&actual)&&!actual.progressive);
}

static void access_units(void)
{
 u8 bytes[128],saved[128];u32 size;
 struct avs_sequence previous={0};struct avs_input input;
 memcpy(bytes,sequence,sizeof(sequence));size=sizeof(sequence);
 memcpy(bytes+size,ipicture,sizeof(ipicture));size+=sizeof(ipicture);
 memcpy(bytes+size,slice,sizeof(slice));size+=sizeof(slice);
 memset(bytes+size,0x5a,sizeof(bytes)-size);memcpy(saved,bytes,sizeof(bytes));
 assert(!avs_input_inspect(bytes,size,&previous,&input));
 assert(input.picture_type==0&&input.sequence_start&&!input.sequence_end&&input.sequence.active);
 assert(!previous.active&&!memcmp(bytes,saved,sizeof(bytes)));
 previous=input.sequence;
 for(unsigned kind=1;kind<=2;kind++){
  const u8 *picture=kind==1?ppicture:bpicture;
  assert(!avs_input_inspect(picture,sizeof(ppicture),&previous,&input));
  assert(input.picture_type==kind&&!input.sequence_start&&input.sequence.active);
  /* Repeated container extradata may prefix P/B AUs during dump_extra. */
  memcpy(bytes,sequence,sizeof(sequence));memcpy(bytes+sizeof(sequence),picture,sizeof(ppicture));
  assert(!avs_input_inspect(bytes,sizeof(sequence)+sizeof(ppicture),&previous,&input));
  assert(input.picture_type==kind&&input.sequence_start&&input.sequence.active);
 }
 for(unsigned length=4;length<7;length++)
  assert(avs_input_inspect(ppicture,length,&previous,&input)==-EINVAL);
 for(unsigned type=0;type<=3;type+=3){
  memcpy(bytes,ppicture,sizeof(ppicture));bytes[6]=(u8)(type<<6);
  assert(avs_input_inspect(bytes,sizeof(ppicture),&previous,&input)==-EINVAL);
 }
 memcpy(bytes,ipicture,sizeof(ipicture));memcpy(bytes+sizeof(ipicture),endcode,sizeof(endcode));
 assert(!avs_input_inspect(bytes,sizeof(ipicture)+sizeof(endcode),&previous,&input));
 assert(input.sequence_end&&!input.sequence.active&&input.picture_type==0);
 struct avs_sequence ended=input.sequence;
 assert(avs_input_inspect(ppicture,sizeof(ppicture),&ended,&input)==-EINVAL);
 memcpy(bytes,sequence,sizeof(sequence));memcpy(bytes+sizeof(sequence),ipicture,sizeof(ipicture));
 assert(!avs_input_inspect(bytes,sizeof(sequence)+sizeof(ipicture),&ended,&input));
 assert(input.sequence.active&&!ended.active);
 /* A recognized field sequence remains a caller's support decision. */
 put_bits(bytes+4,16,1,0);
 assert(!avs_input_inspect(bytes,sizeof(sequence)+sizeof(ipicture),&ended,&input));
 assert(!input.sequence.progressive);
 /* B2/B5 metadata and zero prefix padding retain their exact byte spans. */
 static const u8 metadata[]={0,0,1,0xb5,0x55,0,0,1,0xb2,0x44};
 memset(bytes,0,3);memcpy(bytes+3,sequence,sizeof(sequence));size=3+sizeof(sequence);
 memcpy(bytes+size,metadata,sizeof(metadata));size+=sizeof(metadata);
 memcpy(bytes+size,ipicture,sizeof(ipicture));size+=sizeof(ipicture);
 memcpy(saved,bytes,size);
 assert(!avs_input_inspect(bytes,size,&previous,&input)&&!memcmp(bytes,saved,size));
}

static void failed_admission_keeps_state(void)
{
 struct avs_sequence previous={.width=352,.height=288,.active=true,.progressive=true};
 struct avs_sequence before=previous;struct avs_input input,untouched;
 u8 bytes[128];
 memset(&untouched,0x5a,sizeof(untouched));
 static const struct {u8 data[16];u32 size;} invalid[]={
  {{0,0,1,0xb1},4}, {{0,0,1,0},4},
  {{0,0,1,0xb3,0xff,0xff,0,0,0,1},10},
  {{0,0,1,0xb3,0xff,0xff,0,0,0,1,0xb1,0,0,1,0xb1},15}
 };
 for(unsigned i=0;i<sizeof(invalid)/sizeof(*invalid);i++){
  input=untouched;
  assert(avs_input_inspect(invalid[i].data,invalid[i].size,&previous,&input)==-EINVAL);
  assert(!memcmp(&previous,&before,sizeof(previous))&&!memcmp(&input,&untouched,sizeof(input)));
 }
 for(unsigned what=0;what<4;what++){
  memcpy(bytes,ipicture,sizeof(ipicture));u32 size=sizeof(ipicture);
  if(what==0){memcpy(bytes+size,ppicture,sizeof(ppicture));size+=sizeof(ppicture);}
  if(what==1){memcpy(bytes+size,sequence,sizeof(sequence));size+=sizeof(sequence);}
  if(what==2){bytes[size++]=0;bytes[size++]=0;bytes[size++]=1;bytes[size++]=0xb7;}
  if(what==3){memmove(bytes+1,bytes,size);bytes[0]=0x55;size++;}
  input=untouched;
  assert(avs_input_inspect(bytes,size,&previous,&input)==(what==2?-EOPNOTSUPP:-EINVAL));
  assert(!memcmp(&previous,&before,sizeof(previous))&&!memcmp(&input,&untouched,sizeof(input)));
 }
 assert(avs_input_inspect(NULL,12,&previous,&input)==-EINVAL);
 assert(avs_input_inspect(ipicture,sizeof(ipicture),NULL,&input)==-EINVAL);
 assert(avs_input_inspect(ipicture,sizeof(ipicture),&previous,NULL)==-EINVAL);
 assert(avs_input_inspect(sequence,sizeof(sequence),&previous,&input)==-EINVAL);
 struct avs_sequence inactive={0};
 assert(avs_input_inspect(ipicture,sizeof(ipicture),&inactive,&input)==-EINVAL);
}

int main(void)
{
 sequence_fields();access_units();failed_admission_keeps_state();return 0;
}
'''


class AvsNativeInputTests(unittest.TestCase):
    def test_sequence_and_au_transactions_preserve_bytes_and_reject_invalid_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(SOURCE)
            subprocess.run(['cc', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(path / 'test.c'), '-o', str(path / 'test')],
                           check=True, timeout=30)
            subprocess.run([str(path / 'test')], check=True, timeout=15)


if __name__ == '__main__':
    unittest.main()
