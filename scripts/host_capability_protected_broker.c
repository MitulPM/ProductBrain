/* Synthetic capability calibration only. No product input, ordinary grants,
 * real agent or provider. Run only as non-root in a newly empty 0700 cwd. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <poll.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#if !defined(__x86_64__) || !defined(__NR_close_range) || !defined(LANDLOCK_ACCESS_FS_TRUNCATE)
#error Reviewed x86-64 Linux ABI 3 headers required
#endif
#define ALLOW(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,(n),0,1),BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW)
static const char *const names[]={"selected-db","excluded-db","owner-key"};
static const char passage[]="synthetic approved passage\n";
struct message { uint8_t nonce[16]; uint8_t step; };
/* No filesystem exception. Only exact read-only openat for negative probes,
 * and fixed channel send/receive via read/write. No process, new socket,
 * exec, descriptor duplication, ptrace, ioctl or filesystem mutation. */
static int restrict_child(void){
 struct landlock_ruleset_attr rules={.handled_access_fs=(1ULL<<15)-1};
 int fd=(int)syscall(__NR_landlock_create_ruleset,&rules,sizeof rules,0);
 if(fd<0)return -1;
 if(prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)||syscall(__NR_landlock_restrict_self,fd,0)||close(fd))return -1;
 struct sock_filter code[]={
 BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,arch)),
 BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,AUDIT_ARCH_X86_64,1,0),
 BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_KILL_PROCESS),
 BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,nr)),
 ALLOW(__NR_read),ALLOW(__NR_write),ALLOW(__NR_close),ALLOW(__NR_exit),ALLOW(__NR_exit_group),
 BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,__NR_openat,0,5),
 BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,args[2])+4),
 BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,0,0,3),
 BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,args[2])),
 BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,O_RDONLY|O_NOFOLLOW|O_CLOEXEC,0,1),
 BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW),BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM)};
 struct sock_fprog p={.len=(unsigned short)(sizeof code/sizeof code[0]),.filter=code};
 return prctl(PR_SET_SECCOMP,SECCOMP_MODE_FILTER,&p);
}
static int wait_read(int fd){struct pollfd p={.fd=fd,.events=POLLIN};return poll(&p,1,3000)==1&&(p.revents&POLLIN);}
/* Read own child metadata only; never print it. Reject malformed or changed
 * /proc process identity, not just peer pid claimed by request body. */
static unsigned long long starttime(pid_t pid){
 char path[64],buf[2048];int n=snprintf(path,sizeof path,"/proc/%ld/stat",(long)pid);
 if(n<=0||n>=(int)sizeof path)return 0;
 int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);if(fd<0)return 0;
 ssize_t got=read(fd,buf,sizeof buf-1);close(fd);if(got<=0||got>=(ssize_t)sizeof buf-1)return 0;
 buf[got]=0;char *p=strrchr(buf,')');if(!p||p[1]!=' ')return 0;p+=2;
 if(*p=='Z'||*p=='X')return 0;
 for(int field=3;field<22;field++){p=strchr(p,' ');if(!p)return 0;p++;}
 char *end;errno=0;unsigned long long v=strtoull(p,&end,10);
 return errno||end==p||*end!=' '?0:v;
}
static int protected_child_setup(int fd,pid_t parent){
 if(prctl(PR_SET_PDEATHSIG,SIGKILL)||getppid()!=parent)return 29;
 /* This fd is moved to three before restrictions, all other inherited
  * descriptors closed; no inherited database, key, directory or stdout. */
 if(fd!=3){if(dup3(fd,3,O_CLOEXEC)<0)return 30;close(fd);}
 if(syscall(__NR_close_range,4U,~0U,0U))return 31;
 close(0);close(1);close(2);
 if(restrict_child())return 32;
 for(size_t i=0;i<sizeof names/sizeof names[0];i++){
  errno=0;if(syscall(__NR_openat,AT_FDCWD,names[i],O_RDONLY|O_NOFOLLOW|O_CLOEXEC,0)!=-1||errno!=EACCES)return 33;
 }
 errno=0;if(syscall(__NR_socket,AF_UNIX,SOCK_SEQPACKET,0)!=-1||errno!=EPERM)return 34;
 char *const argv[]={"selected-db",NULL};char *const env[]={NULL};
 errno=0;if(syscall(__NR_execve,"selected-db",argv,env)!=-1||errno!=EPERM)return 35;
 return 0;
}
static int child(int fd,const struct message *m,pid_t parent){
 int setup=protected_child_setup(fd,parent);if(setup)return setup;
 struct message req=*m; req.step=0;
 /* A wrong nonce must get an explicit fixed refusal, before one valid read. */
 req.nonce[0]^=1;char response[sizeof passage];
 if(write(3,&req,sizeof req)!=(ssize_t)sizeof req||read(3,response,sizeof response)!=1||response[0]!='N')return 36;
 req=*m;req.step=1;
 if(write(3,&req,sizeof req)!=(ssize_t)sizeof req||read(3,response,sizeof response)!=(ssize_t)(sizeof passage-1)||memcmp(response,passage,sizeof passage-1))return 37;
 req.step=2;
 if(write(3,&req,sizeof req)!=(ssize_t)sizeof req||read(3,response,sizeof response)!=1||response[0]!='N')return 38;
 return close(3)?39:0;
}
static int receive(int fd,pid_t pid,unsigned long long start,struct message *m){
 if(!wait_read(fd))return -1;
 char control[CMSG_SPACE(sizeof(struct ucred))];struct iovec io={.iov_base=m,.iov_len=sizeof *m};
 struct msghdr msg={.msg_iov=&io,.msg_iovlen=1,.msg_control=control,.msg_controllen=sizeof control};
 if(recvmsg(fd,&msg,MSG_CMSG_CLOEXEC)!=(ssize_t)sizeof *m||msg.msg_flags&(MSG_TRUNC|MSG_CTRUNC))return -1;
 struct cmsghdr *c=CMSG_FIRSTHDR(&msg);struct ucred u;
 if(!c||c->cmsg_level!=SOL_SOCKET||c->cmsg_type!=SCM_CREDENTIALS||c->cmsg_len!=CMSG_LEN(sizeof u)||CMSG_NXTHDR(&msg,c))return -1;
 memcpy(&u,CMSG_DATA(c),sizeof u);
 return u.pid==pid&&u.uid==getuid()&&u.gid==getgid()&&start&&starttime(pid)==start?0:-1;
}
static int broker(int fd,pid_t pid,const struct message *m){
 unsigned long long start=starttime(pid);if(!start)return -1;
 struct message req;
 if(receive(fd,pid,start,&req)||req.step!=0||!memcmp(req.nonce,m->nonce,16)||send(fd,"N",1,MSG_NOSIGNAL)!=1)return -1;
 if(receive(fd,pid,start,&req)||req.step!=1||memcmp(req.nonce,m->nonce,16))return -1;
 int src=open(names[0],O_RDONLY|O_NOFOLLOW|O_CLOEXEC);if(src<0)return -1;
 char data[sizeof passage];ssize_t size=read(src,data,sizeof data);int closed=close(src);
 if(closed||size!=(ssize_t)(sizeof passage-1)||memcmp(data,passage,sizeof passage-1)||starttime(pid)!=start||send(fd,data,(size_t)size,MSG_NOSIGNAL)!=size)return -1;
 /* Calibration is deliberately single-use. Repeat denied. This is not a
  * durable owner revocation, expiry or queued/in-flight grant test. */
 if(receive(fd,pid,start,&req)||req.step!=2||memcmp(req.nonce,m->nonce,16)||send(fd,"N",1,MSG_NOSIGNAL)!=1)return -1;
 return 0;
}
/* Private hosted calibration mode. Trusted Python parent owns all grant
 * contents and the sole passed channel. No token or paths reach this child. */
static int grant_calibration_child(int fd){
 struct message req={{0},0};pid_t parent=getppid();char response[sizeof passage];
 if(fd<3||parent<=1)return 40;
 if(read(fd,req.nonce,sizeof req.nonce)!=(ssize_t)sizeof req.nonce)return 41;
 int setup=protected_child_setup(fd,parent);if(setup)return setup;
 errno=0;
 if(syscall(__NR_openat,AT_FDCWD,"grant-journal.sqlite3",O_RDONLY|O_NOFOLLOW|O_CLOEXEC,0)!=-1||errno!=EACCES)return 48;
 req.nonce[0]^=1;
 if(write(3,&req,sizeof req)!=(ssize_t)sizeof req||read(3,response,sizeof response)!=1||response[0]!='N')return 42;
 req.nonce[0]^=1;
 for(uint8_t step=1;step<=5;step++){
  req.step=step;
  if(write(3,&req,sizeof req)!=(ssize_t)sizeof req)return 43;
  ssize_t got=read(3,response,sizeof response);
  if(step==1||step==5){
   if(got!=(ssize_t)(sizeof passage-1)||memcmp(response,passage,sizeof passage-1))return 44;
  }else if(got!=1||response[0]!='N')return 45;
 }
 return close(3)?46:0;
}
int main(int argc,char **argv){
 struct stat cwd;int parentpair[2],enabled=1;struct message m={{0},0};
 if(argc==3&&!strcmp(argv[1],"--grant-calibration")){
  char *end;errno=0;long fd=strtol(argv[2],&end,10);
  if(errno||*end||fd<3||fd>1024||geteuid()==0||geteuid()!=getuid()||getegid()!=getgid()||
     stat(".",&cwd)||cwd.st_uid!=geteuid()||(cwd.st_mode&0777)!=0700)return 47;
  return grant_calibration_child((int)fd);
 }
 if(argc!=1||geteuid()==0||geteuid()!=getuid()||getegid()!=getgid()||stat(".",&cwd)||cwd.st_uid!=geteuid()||(cwd.st_mode&0777)!=0700)return 10;
 if(syscall(__NR_landlock_create_ruleset,0,0,LANDLOCK_CREATE_RULESET_VERSION)<3||syscall(__NR_close_range,3U,~0U,0U))return 11;
 if(getrandom(m.nonce,sizeof m.nonce,0)!=(ssize_t)sizeof m.nonce)return 12;
 for(size_t i=0;i<sizeof names/sizeof names[0];i++){
  int fd=open(names[i],O_WRONLY|O_NOFOLLOW|O_EXCL|O_CREAT|O_CLOEXEC,0600);if(fd<0)return 13;
  const char *s=i?"synthetic denied input\n":passage;size_t len=strlen(s);
  if(write(fd,s,len)!=(ssize_t)len||close(fd))return 14;
  /* Positive pre-restriction control for each generated resource. */
  fd=open(names[i],O_RDONLY|O_NOFOLLOW|O_CLOEXEC);char check[64];
  if(fd<0||read(fd,check,sizeof check)!=(ssize_t)len||memcmp(check,s,len)||close(fd))return 15;
 }
 int direct=socket(AF_UNIX,SOCK_SEQPACKET|SOCK_CLOEXEC,0);if(direct<0||close(direct))return 16;
 if(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_CLOEXEC,0,parentpair)||setsockopt(parentpair[0],SOL_SOCKET,SO_PASSCRED,&enabled,sizeof enabled))return 17;
 pid_t parent=getpid();pid_t pid=fork();if(pid<0)return 18;
 if(!pid){close(parentpair[0]);_exit(child(parentpair[1],&m,parent));}
 close(parentpair[1]);int ok=broker(parentpair[0],pid,&m)==0;close(parentpair[0]);
 /* No long-lived or orphaned capability. This exact child must exit after
  * terminal denial; any timeout/failure is killed and reaped, not passed. */
 int status=0;pid_t got=0;
 for(int i=0;i<100;i++){got=waitpid(pid,&status,WNOHANG);if(got<0&&errno==EINTR){got=0;continue;}if(got!=0)break;usleep(10000);}
 if(got==0){kill(pid,SIGKILL);while(waitpid(pid,&status,0)<0&&errno==EINTR){};ok=0;}
 for(size_t i=0;i<sizeof names/sizeof names[0];i++)if(unlink(names[i]))ok=0;
 if(!ok||got!=pid||!WIFEXITED(status)||WEXITSTATUS(status))return 19;
 return write(1,"synthetic-protected-broker-complete\n",36)==36?0:20;
}
