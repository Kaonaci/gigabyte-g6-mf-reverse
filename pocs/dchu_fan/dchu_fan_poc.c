#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt

#include <linux/acpi.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/uuid.h>

static const guid_t insyde_dchu_guid =
	GUID_INIT(0x93f224e4, 0xfbdc, 0x4bbf,
		  0xad, 0xd6, 0xdb, 0x71, 0xbd, 0xc0, 0xaf, 0xad);

#define FAN_MODE_AUTOMATIC 0x00
#define FAN_MODE_MAXIMUM   0x01
#define FAN_MODE_CUSTOM    0x06

#define EC_REG_GFOF        0xE7

#define ANCHOR_MIN_T       45
#define ANCHOR_MIN_P       28
#define ANCHOR_MAX_T       100
#define ANCHOR_MAX_P       100

struct curve_point {
	u8 temp_c;
	u8 pct;
};

struct fan_curve {
	struct curve_point p1;
	struct curve_point p2;
};

struct fan_0d_snapshot {
	u8 mode_mask;
	u8 cpu_p1_p2[4];
	u8 gpu_p1_p2[4];
};

// Performs round-half-to-even integer division matching CC40.exe Math.Round(..., 0).
static u16 div_round_half_even(u32 num, u32 den)
{
	u32 q = num / den;
	u32 r = num % den;
	u32 twice_r = r * 2;

	if (twice_r > den) {
		return (u16)(q + 1);
	}
	if (twice_r == den && (q & 1) != 0) {
		return (u16)(q + 1);
	}
	return (u16)q;
}

// Converts UI percentage (0..100) to 8-bit PWM duty (0..255).
static u8 pct_to_duty(u8 pct)
{
	return (u8)div_round_half_even((u32)pct * 255U, 100U);
}

// Computes Q12.4 curve slope between (t_a, p_a) and (t_b, p_b).
static u16 calc_slope_q12_4(u8 t_a, u8 p_a, u8 t_b, u8 p_b)
{
	u32 num = (u32)(p_b - p_a) * 255U * 16U;
	u32 den = 100U * (u32)(t_b - t_a);

	return div_round_half_even(num, den);
}

// Writes a 16-bit big-endian integer into dst[0..1].
static void put_be16(u8 *dst, u16 val)
{
	dst[0] = (u8)((val >> 8) & 0xFF);
	dst[1] = (u8)(val & 0xFF);
}

// Evaluates \_SB.DCHU._DSM with a 256-byte zero-padded buffer wrapped in a 1-element Package.
static union acpi_object *dchu_dsm_call(acpi_handle handle,
					u64 command,
					const u8 *in_buf,
					size_t in_len)
{
	u8 payload[256] = { 0 };
	union acpi_object buf_arg;
	union acpi_object pkg_arg;

	if (in_buf != NULL && in_len > 0) {
		if (in_len > sizeof(payload)) {
			in_len = sizeof(payload);
		}
		memcpy(payload, in_buf, in_len);
	}

	buf_arg.type = ACPI_TYPE_BUFFER;
	buf_arg.buffer.length = sizeof(payload);
	buf_arg.buffer.pointer = payload;

	pkg_arg.type = ACPI_TYPE_PACKAGE;
	pkg_arg.package.count = 1;
	pkg_arg.package.elements = &buf_arg;

	return acpi_evaluate_dsm(handle, &insyde_dchu_guid, 0, command, &pkg_arg);
}

// Sends SetDCHU_Data(0x79, [mode, 0x00, 0x00, 0x01]) via _DSM.
static int dchu_set_fan_mode(acpi_handle dchu_handle, u8 mode)
{
	u8 req[4] = { mode, 0x00, 0x00, 0x01 };
	union acpi_object *obj;

	obj = dchu_dsm_call(dchu_handle, 0x79, req, sizeof(req));
	if (obj == NULL) {
		pr_err("set_fan_mode(0x%02X): _DSM returned NULL\n", mode);
		return -EIO;
	}

	if (obj->type == ACPI_TYPE_INTEGER) {
		pr_info("set_fan_mode(0x%02X) -> ret=%llu\n", mode, obj->integer.value);
	} else {
		pr_info("set_fan_mode(0x%02X) -> obj_type=%u\n", mode, obj->type);
	}

	ACPI_FREE(obj);
	return 0;
}

// Sends SetDCHU_Data(0x79, [duty, 0x00, 0x00, 0x0E]) via _DSM.
static int dchu_set_auto_duty_raw(acpi_handle dchu_handle, u8 duty)
{
	u8 req[4] = { duty, 0x00, 0x00, 0x0E };
	union acpi_object *obj;

	obj = dchu_dsm_call(dchu_handle, 0x79, req, sizeof(req));
	if (obj == NULL) {
		pr_err("set_auto_duty(0x%02X): _DSM returned NULL\n", duty);
		return -EIO;
	}

	if (obj->type == ACPI_TYPE_INTEGER) {
		pr_info("set_auto_duty(0x%02X) -> ret=%llu\n", duty, obj->integer.value);
	} else {
		pr_info("set_auto_duty(0x%02X) -> obj_type=%u\n", duty, obj->type);
	}

	ACPI_FREE(obj);
	return 0;
}

// Uploads custom CPU and GPU curves via SetDCHU_Data(0x0E, 256-byte buffer).
static int dchu_set_custom_curves(acpi_handle dchu_handle,
				  const struct fan_curve *cpu,
				  const struct fan_curve *gpu)
{
	u8 buf[256] = { 0 };
	union acpi_object *obj;

	buf[0x02] = cpu->p1.temp_c;
	buf[0x03] = pct_to_duty(cpu->p1.pct);
	buf[0x04] = cpu->p2.temp_c;
	buf[0x05] = pct_to_duty(cpu->p2.pct);

	buf[0x06] = gpu->p1.temp_c;
	buf[0x07] = pct_to_duty(gpu->p1.pct);
	buf[0x08] = gpu->p2.temp_c;
	buf[0x09] = pct_to_duty(gpu->p2.pct);

	// Preserve 3rd fan channel factory defaults (00 03 00 05) and slope (0x0028).
	buf[0x0B] = 0x03;
	buf[0x0D] = 0x05;

	put_be16(&buf[0x0E], calc_slope_q12_4(ANCHOR_MIN_T, ANCHOR_MIN_P,
					      cpu->p1.temp_c, cpu->p1.pct));
	put_be16(&buf[0x10], calc_slope_q12_4(cpu->p1.temp_c, cpu->p1.pct,
					      cpu->p2.temp_c, cpu->p2.pct));
	put_be16(&buf[0x12], calc_slope_q12_4(cpu->p2.temp_c, cpu->p2.pct,
					      ANCHOR_MAX_T, ANCHOR_MAX_P));

	put_be16(&buf[0x14], calc_slope_q12_4(ANCHOR_MIN_T, ANCHOR_MIN_P,
					      gpu->p1.temp_c, gpu->p1.pct));
	put_be16(&buf[0x16], calc_slope_q12_4(gpu->p1.temp_c, gpu->p1.pct,
					      gpu->p2.temp_c, gpu->p2.pct));
	put_be16(&buf[0x18], calc_slope_q12_4(gpu->p2.temp_c, gpu->p2.pct,
					      ANCHOR_MAX_T, ANCHOR_MAX_P));

	put_be16(&buf[0x1E], 0x0028);

	obj = dchu_dsm_call(dchu_handle, 0x0E, buf, sizeof(buf));
	if (obj == NULL) {
		pr_err("set_custom_curves: _DSM returned NULL\n");
		return -EIO;
	}

	if (obj->type == ACPI_TYPE_INTEGER) {
		pr_info("set_custom_curves -> ret=%llu\n", obj->integer.value);
	} else {
		pr_info("set_custom_curves -> obj_type=%u\n", obj->type);
	}

	ACPI_FREE(obj);
	return 0;
}

// Reads mode bitmask and active CPU/GPU P1/P2 points from CC30 0x0D buffer.
static int dchu_read_0d(acpi_handle dchu_handle, struct fan_0d_snapshot *out)
{
	union acpi_object *obj;

	obj = dchu_dsm_call(dchu_handle, 0x0D, NULL, 0);
	if (obj == NULL) {
		return -EIO;
	}

	if (obj->type != ACPI_TYPE_BUFFER || obj->buffer.length < 0x20) {
		ACPI_FREE(obj);
		return -EINVAL;
	}

	out->mode_mask = obj->buffer.pointer[0x0E];
	memcpy(out->cpu_p1_p2, &obj->buffer.pointer[0x12], 4);
	memcpy(out->gpu_p1_p2, &obj->buffer.pointer[0x1A], 4);

	ACPI_FREE(obj);
	return 0;
}

// Reads \_SB.PC00.LPCB.EC.GFOF via ACPI evaluation.
static int read_acpi_gfof(u64 *val_out)
{
	unsigned long long val = 0;
	acpi_status status;

	status = acpi_evaluate_integer(NULL, "\\_SB.PC00.LPCB.EC.GFOF", NULL, &val);
	if (ACPI_FAILURE(status)) {
		return -EIO;
	}

	*val_out = val;
	return 0;
}

// Logs 0x0D mode mask, CPU/GPU P1/P2 points, and GFOF via both ACPI and ec_read().
static void log_fan_state(acpi_handle dchu_handle, const char *label)
{
	struct fan_0d_snapshot snap = { 0 };
	u64 gfof_acpi = 0;
	u8 gfof_ec = 0;
	int rc_0d = dchu_read_0d(dchu_handle, &snap);
	int rc_acpi = read_acpi_gfof(&gfof_acpi);
	int rc_ec = ec_read(EC_REG_GFOF, &gfof_ec);

	pr_info("[%s] 0x0D[0E]=0x%02X(rc=%d) | GFOF_ACPI=0x%02llX(rc=%d) | GFOF_EC=0x%02X(rc=%d) | CPU=(%uC,0x%02X)->(%uC,0x%02X) | GPU=(%uC,0x%02X)->(%uC,0x%02X)\n",
		label,
		snap.mode_mask, rc_0d,
		gfof_acpi, rc_acpi,
		gfof_ec, rc_ec,
		snap.cpu_p1_p2[0], snap.cpu_p1_p2[1],
		snap.cpu_p1_p2[2], snap.cpu_p1_p2[3],
		snap.gpu_p1_p2[0], snap.gpu_p1_p2[1],
		snap.gpu_p1_p2[2], snap.gpu_p1_p2[3]);
}

static int __init dchu_fan_poc_init(void)
{
	static const u8 auto_steps[] = { 0, 10, 50 };
	static const struct fan_curve test_cpu = {
		.p1 = { .temp_c = 58, .pct = 48 },
		.p2 = { .temp_c = 78, .pct = 68 },
	};
	static const struct fan_curve test_gpu = {
		.p1 = { .temp_c = 62, .pct = 56 },
		.p2 = { .temp_c = 82, .pct = 70 },
	};
	static const struct fan_curve default_cpu = {
		.p1 = { .temp_c = 60, .pct = 50 },
		.p2 = { .temp_c = 80, .pct = 66 },
	};
	static const struct fan_curve default_gpu = {
		.p1 = { .temp_c = 60, .pct = 58 },
		.p2 = { .temp_c = 80, .pct = 66 },
	};
	acpi_handle dchu_handle = NULL;
	acpi_status status;
	struct fan_0d_snapshot initial_snap = { 0 };
	u8 initial_gfof = 0;
	int has_initial_0d;
	int has_initial_gfof;
	size_t i;

	status = acpi_get_handle(NULL, "\\_SB.DCHU", &dchu_handle);
	if (ACPI_FAILURE(status)) {
		pr_err("Failed to get \\_SB.DCHU handle\n");
		return -ENODEV;
	}

	has_initial_0d = (dchu_read_0d(dchu_handle, &initial_snap) == 0);
	has_initial_gfof = (ec_read(EC_REG_GFOF, &initial_gfof) == 0);
	log_fan_state(dchu_handle, "Initial");

	// 1. Automatic mode + slider steps 0%, 10%, 50%.
	dchu_set_fan_mode(dchu_handle, FAN_MODE_AUTOMATIC);
	msleep(300);
	log_fan_state(dchu_handle, "Automatic");

	for (i = 0; i < ARRAY_SIZE(auto_steps); i++) {
		char tag[24];
		u8 duty = pct_to_duty(auto_steps[i]);

		snprintf(tag, sizeof(tag), "Auto %u%%", auto_steps[i]);
		dchu_set_auto_duty_raw(dchu_handle, duty);
		msleep(400);
		log_fan_state(dchu_handle, tag);
	}

	// 2. Maximum mode check.
	dchu_set_fan_mode(dchu_handle, FAN_MODE_MAXIMUM);
	msleep(1000);
	log_fan_state(dchu_handle, "Maximum");

	// 3. Custom mode + slight edits to all 4 user points (CPU P1/P2, GPU P1/P2).
	dchu_set_fan_mode(dchu_handle, FAN_MODE_CUSTOM);
	msleep(300);
	dchu_set_custom_curves(dchu_handle, &test_cpu, &test_gpu);
	msleep(500);
	log_fan_state(dchu_handle, "Custom edited");

	// 4. Restore default curves, initial GFOF, and initial mode.
	dchu_set_custom_curves(dchu_handle, &default_cpu, &default_gpu);
	if (has_initial_gfof) {
		dchu_set_auto_duty_raw(dchu_handle, initial_gfof);
	}
	if (has_initial_0d && initial_snap.mode_mask == 0x04) {
		dchu_set_fan_mode(dchu_handle, FAN_MODE_CUSTOM);
	} else if (has_initial_0d && initial_snap.mode_mask == 0x10) {
		dchu_set_fan_mode(dchu_handle, FAN_MODE_MAXIMUM);
	} else {
		dchu_set_fan_mode(dchu_handle, FAN_MODE_AUTOMATIC);
	}
	msleep(300);
	log_fan_state(dchu_handle, "Restored");

	return 0;
}

static void __exit dchu_fan_poc_exit(void)
{
	pr_info("Unloaded\n");
}

module_init(dchu_fan_poc_init);
module_exit(dchu_fan_poc_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Gigabyte G6 MF DCHU fan mode, GFOF, and curve getter PoC");