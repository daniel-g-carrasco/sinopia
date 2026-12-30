// SPDX-License-Identifier: GPL-3.0-or-later
/* Record a fatal signal on the worker's existing private stderr. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdbool.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <ucontext.h>
#include <unistd.h>

static char *append(char *out, const char *text)
{
	while (*text)
		*out++ = *text++;
	return out;
}

static char *append_hex(char *out, uintptr_t value)
{
	static const char digits[] = "0123456789abcdef";
	unsigned int shift = (sizeof(value) * 8) - 4;

	out = append(out, "0x");
	while (shift && !(value >> shift))
		shift -= 4;
	for (; shift; shift -= 4)
		*out++ = digits[(value >> shift) & 15];
	*out++ = digits[value & 15];
	return out;
}

static void record_maps(void)
{
	char buffer[4096];
	int fd = open("/proc/self/maps", O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		return;
	for (unsigned int i = 0; i < 128; ++i) {
		ssize_t count = read(fd, buffer, sizeof(buffer));
		if (count <= 0 || write(STDERR_FILENO, buffer, count) != count)
			break;
	}
	close(fd);
}

static void record_fault(int signum, siginfo_t *info, void *signal_context)
{
	const ucontext_t *context = signal_context;
	uintptr_t pc, lr = 0;
	const bool has_address = info->si_code > 0 && signum != SIGABRT;
	char record[160];

#if defined(__aarch64__)
	pc = context->uc_mcontext.pc;
	lr = context->uc_mcontext.regs[30];
#elif defined(__x86_64__)
	pc = context->uc_mcontext.gregs[REG_RIP];
#else
#error unsupported signal context
#endif
	char *end = append(record, "\nSINOPIA_FAULT sig=");
	end = append_hex(end, signum);
	end = append(end, " address=");
	end = has_address ? append_hex(end, (uintptr_t)info->si_addr) : append(end, "unavailable");
	end = append_hex(append(end, " pc="), pc);
	end = append_hex(append(end, " lr="), lr);
	end = append(end, "\nSINOPIA_MAPS_BEGIN\n");
	(void)write(STDERR_FILENO, record, end - record);
	record_maps();
	static const char maps_end[] = "\nSINOPIA_MAPS_END\n";
	(void)write(STDERR_FILENO, maps_end, sizeof(maps_end) - 1);
	/* Keep the original signal in the wait result without letting a crash
	 * reach a host core handler. SA_RESETHAND restored the default action.
	 */
	(void)syscall(SYS_prctl, PR_SET_DUMPABLE, 0, 0, 0, 0);
	if (raise(signum) != 0)
		_exit(128 + signum);
}

static int install_handler(int signum)
{
	const unsigned int flags = SA_SIGINFO | SA_ONSTACK | SA_RESETHAND;
#if defined(__aarch64__)
	/* Use the ARM64 Linux ABI. Glibc's struct sigaction, used by the
	 * cross compiler, has a different layout from Bionic's wrapper.
	 */
	const struct {
		void (*handler)(int, siginfo_t *, void *);
		unsigned long flags;
		void (*restorer)(void);
		uint64_t mask;
	} action = {record_fault, flags, NULL, 0};
	return syscall(SYS_rt_sigaction, signum, &action, NULL, sizeof(action.mask));
#else
	struct sigaction action = {.sa_sigaction = record_fault, .sa_flags = flags};
	sigemptyset(&action.sa_mask);
	return sigaction(signum, &action, NULL);
#endif
}

__attribute__((constructor))
static void install_trial_crash_handlers(void)
{
	const char *enabled = getenv("SINOPIA_RADIO_CRASH");
	if (!enabled || enabled[0] != '1' || enabled[1])
		return;
	const int fatal_signals[] = {SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGABRT, SIGSYS, SIGTRAP};
	for (unsigned int i = 0; i < sizeof(fatal_signals) / sizeof(*fatal_signals); ++i) {
		if (install_handler(fatal_signals[i]) != 0) {
			static const char error[] = "crash handler registration failed\n";
			(void)write(STDERR_FILENO, error, sizeof(error) - 1);
		}
	}
}
