/* Hosted-only synthetic capability source, never a production grant or a
 * substitute for namespace isolation. Run only as an ordinary non-root uid
 * in a new empty private 0700 temporary directory. No input arguments. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#if !defined(__x86_64__) || !defined(__NR_close_range) || !defined(LANDLOCK_ACCESS_FS_TRUNCATE)
#error Host must provide reviewed x86_64 Linux headers with Landlock ABI 3 definitions.
#endif

#define ALLOW(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K, (n), 0, 1), BPF_STMT(BPF_RET|BPF_K, SECCOMP_RET_ALLOW)

static int create_fixture(const char *name) {
    int fd=open(name,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd<0)return -1;
    int ok=(write(fd,"x",1)==1);
    return close(fd)==0&&ok?0:-1;
}

/* Default deny, architecture bound; only read-only opens and fixed I/O.
 * No process, socket, exec, mmap, directory mutation or descriptor duplication. */
static int limit_syscalls(void) {
    struct sock_filter code[]={
        BPF_STMT(BPF_LD|BPF_W|BPF_ABS, offsetof(struct seccomp_data,arch)),
        BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,AUDIT_ARCH_X86_64,1,0),
        BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,nr)),
        ALLOW(__NR_read),ALLOW(__NR_write),ALLOW(__NR_close),ALLOW(__NR_exit),ALLOW(__NR_exit_group),
        BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,__NR_openat,0,5),
        /* Exact low/high 32-bit flag words; no O_CREAT, O_PATH, etc. */
        BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,args[2])+4),
        BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,0,0,3),
        BPF_STMT(BPF_LD|BPF_W|BPF_ABS,offsetof(struct seccomp_data,args[2])),
        BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,O_RDONLY|O_CLOEXEC|O_NOFOLLOW,0,1),
        BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW),
        BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM)
    };
    struct sock_fprog program={.len=(unsigned short)(sizeof(code)/sizeof(code[0])),.filter=code};
    return prctl(PR_SET_SECCOMP,SECCOMP_MODE_FILTER,&program);
}

int main(int argc,char **argv) {
    (void)argv;
    struct stat cwd;
    int pair[2]; char byte;
    if(argc!=1||geteuid()==0||stat(".",&cwd)||cwd.st_uid!=geteuid()||
       (cwd.st_mode&0777)!=0700)return 10;
    /* Refuse if we cannot close inherited authority; keep only stdout as
     * a potential fixed-status output channel (no raw data emitted). */
    if(syscall(__NR_close_range,3U,~0U,0U)!=0)return 11;
    close(0);close(2);
    if(create_fixture("selected")||create_fixture("excluded"))return 12;
    /* Positive controls are real before confinement, without using a
     * destination, starting a process, or reading anything outside the fixture. */
    for(int i=0;i<2;i++){
        int fd=open(i?"excluded":"selected",O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
        if(fd<0||read(fd,&byte,1)!=1||byte!='x'||close(fd)!=0)return 26;
    }
    int control=socket(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0);
    if(control<0||close(control)!=0)return 27;
    long abi=syscall(__NR_landlock_create_ruleset,0,0,LANDLOCK_CREATE_RULESET_VERSION);
    if(abi<3||abi>1000)return 13;
    char number[32];int size=snprintf(number,sizeof number,"abi=%ld\n",abi);
    if(size<=0||size>=(int)sizeof number||write(1,number,(size_t)size)!=size)return 28;
    struct landlock_ruleset_attr rule={.handled_access_fs=(1ULL<<15)-1};
    int ruleset=(int)syscall(__NR_landlock_create_ruleset,&rule,sizeof(rule),0);
    if(ruleset<0)return 14;
    int selected=open("selected",O_PATH|O_NOFOLLOW|O_CLOEXEC);
    if(selected<0)return 15;
    struct landlock_path_beneath_attr allowed={.allowed_access=LANDLOCK_ACCESS_FS_READ_FILE,.parent_fd=selected};
    if(syscall(__NR_landlock_add_rule,ruleset,LANDLOCK_RULE_PATH_BENEATH,&allowed,0)!=0)return 16;
    if(socketpair(AF_UNIX,SOCK_STREAM|SOCK_CLOEXEC,0,pair)!=0)return 17;
    if(prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)!=0||
       syscall(__NR_landlock_restrict_self,ruleset,0)!=0)return 18;
    if(close(selected)!=0||close(ruleset)!=0||limit_syscalls()!=0)return 19;
    /* All checks below are in the restricted context. Only anonymous local
     * channel and generated files, no network destination or real executable. */
    int fd=(int)syscall(__NR_openat,AT_FDCWD,"selected",O_RDONLY|O_CLOEXEC|O_NOFOLLOW,0);
    if(fd<0||read(fd,&byte,1)!=1||byte!='x'||close(fd)!=0)return 20;
    errno=0;
    if(syscall(__NR_openat,AT_FDCWD,"excluded",O_RDONLY|O_CLOEXEC|O_NOFOLLOW,0)!=-1||errno!=EACCES)return 21;
    errno=0;
    if(syscall(__NR_openat,AT_FDCWD,"selected",O_WRONLY|O_CLOEXEC,0)!=-1||errno!=EPERM)return 22;
    if(write(pair[0],"y",1)!=1||read(pair[1],&byte,1)!=1||byte!='y')return 23;
    errno=0;
    if(syscall(__NR_socket,AF_UNIX,SOCK_STREAM,0)!=-1||errno!=EPERM)return 24;
    errno=0;
    char *const args[]={"selected",0};char *const env[]={0};
    if(syscall(__NR_execve,"selected",args,env)!=-1||errno!=EPERM)return 25;
    if(close(pair[0])!=0||close(pair[1])!=0||write(1,"complete\n",9)!=9)return 29;
    return 0;
}
