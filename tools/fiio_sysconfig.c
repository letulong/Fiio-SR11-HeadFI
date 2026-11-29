#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <ctype.h>
#include <dlfcn.h>

typedef int (*sqlite3_open_fn)(const char *filename, void **ppDb);
typedef int (*sqlite3_exec_fn)(void *pDb, const char *sql, int (*callback)(void*,int,char**,char**), void *arg, char **errmsg);
typedef int (*sqlite3_close_fn)(void *pDb);
typedef void (*sqlite3_free_fn)(void *ptr);
typedef int (*sqlite3_prepare_v2_fn)(void *pDb, const char *zSql, int nByte, void **ppStmt, const char **pzTail);
typedef int (*sqlite3_bind_int64_fn)(void *pStmt, int idx, int64_t val);
typedef int (*sqlite3_bind_text_fn)(void *pStmt, int idx, const char *val, int nBytes, void (*destructor)(void*));
typedef int (*sqlite3_step_fn)(void *pStmt);
typedef int (*sqlite3_finalize_fn)(void *pStmt);
typedef const char *(*sqlite3_errmsg_fn)(void *pDb);

#define SQLITE_OK   0
#define SQLITE_DONE 101

static int is_valid_ident(const char *s) {
    if (!s || (!isalpha((unsigned char)s[0]) && s[0] != '_')) return 0;
    for (size_t i = 1; s[i]; i++) {
        if (!isalnum((unsigned char)s[i]) && s[i] != '_') return 0;
    }
    return 1;
}

static int parse_int64_strict(const char *s, int64_t *out) {
    if (!s || !s[0]) return 0;
    char *end = NULL;
    long long v = strtoll(s, &end, 10);
    if (end == s || *end != '\0') return 0;
    *out = (int64_t)v;
    return 1;
}

static int print_callback(void *arg, int argc, char **argv, char **azColName) {
    (void)arg;
    for (int i = 0; i < argc; i++) {
        printf("%s = %s\n", azColName[i], argv[i] ? argv[i] : "NULL");
    }
    return 0;
}

int main(int argc, char **argv) {
    void *lib = dlopen("/usr/lib/libsqlite3.so.0", RTLD_NOW);
    if (!lib) {
        lib = dlopen("/usr/lib/libsqlite3.so", RTLD_NOW);
    }
    if (!lib) {
        lib = dlopen("libsqlite3.so.0", RTLD_NOW);
    }
    if (!lib) {
        fprintf(stderr, "Failed to load libsqlite3.so: %s\n", dlerror());
        return 1;
    }

    sqlite3_open_fn s_open = (sqlite3_open_fn)dlsym(lib, "sqlite3_open");
    sqlite3_exec_fn s_exec = (sqlite3_exec_fn)dlsym(lib, "sqlite3_exec");
    sqlite3_close_fn s_close = (sqlite3_close_fn)dlsym(lib, "sqlite3_close");
    sqlite3_free_fn s_free = (sqlite3_free_fn)dlsym(lib, "sqlite3_free");
    sqlite3_prepare_v2_fn s_prepare = (sqlite3_prepare_v2_fn)dlsym(lib, "sqlite3_prepare_v2");
    sqlite3_bind_int64_fn s_bind_i64 = (sqlite3_bind_int64_fn)dlsym(lib, "sqlite3_bind_int64");
    sqlite3_bind_text_fn s_bind_text = (sqlite3_bind_text_fn)dlsym(lib, "sqlite3_bind_text");
    sqlite3_step_fn s_step = (sqlite3_step_fn)dlsym(lib, "sqlite3_step");
    sqlite3_finalize_fn s_finalize = (sqlite3_finalize_fn)dlsym(lib, "sqlite3_finalize");
    sqlite3_errmsg_fn s_errmsg = (sqlite3_errmsg_fn)dlsym(lib, "sqlite3_errmsg");

    if (!s_open || !s_exec || !s_close || !s_prepare || !s_bind_i64 || !s_bind_text || !s_step || !s_finalize) {
        fprintf(stderr, "Failed to resolve sqlite3 symbols\n");
        dlclose(lib);
        return 1;
    }

    const char *db_path = getenv("FIIO_SYSCONFIG_DB");
    if (!db_path || !db_path[0]) db_path = "/usr/data/fiio/db/sysconfig.db";
    void *db = NULL;
    int rc = s_open(db_path, &db);
    if (rc != SQLITE_OK || !db) {
        fprintf(stderr, "Failed to open %s: %s\n", db_path,
                (db && s_errmsg) ? s_errmsg(db) : "unknown");
        if (db) s_close(db);
        dlclose(lib);
        return 1;
    }

    int exit_code = 0;
    char *errmsg = NULL;
    if (argc >= 4 && strcmp(argv[1], "set") == 0) {
        if (!is_valid_ident(argv[2])) {
            fprintf(stderr, "Invalid column name: %s\n", argv[2]);
            exit_code = 1;
        } else {
            char sql[256];
            int n = snprintf(sql, sizeof(sql), "UPDATE SYSCONFIG SET %s = ?1 WHERE ID = 1;", argv[2]);
            if (n < 0 || (size_t)n >= sizeof(sql)) {
                fprintf(stderr, "Column name too long\n");
                exit_code = 1;
            } else {
                void *stmt = NULL;
                rc = s_prepare(db, sql, -1, &stmt, NULL);
                if (rc != SQLITE_OK || !stmt) {
                    fprintf(stderr, "SQL prepare error: %s\n", s_errmsg ? s_errmsg(db) : "unknown");
                    exit_code = 1;
                } else {
                    int64_t ival = 0;
                    if (parse_int64_strict(argv[3], &ival)) {
                        rc = s_bind_i64(stmt, 1, ival);
                    } else {
                        rc = s_bind_text(stmt, 1, argv[3], -1, NULL);
                    }
                    if (rc != SQLITE_OK || s_step(stmt) != SQLITE_DONE) {
                        fprintf(stderr, "SQL error: %s\n", s_errmsg ? s_errmsg(db) : "unknown");
                        exit_code = 1;
                    } else {
                        printf("Updated SYSCONFIG %s = %s\n", argv[2], argv[3]);
                    }
                    s_finalize(stmt);
                }
            }
        }
    } else if (argc >= 3 && strcmp(argv[1], "get") == 0) {
        if (!is_valid_ident(argv[2])) {
            fprintf(stderr, "Invalid column name: %s\n", argv[2]);
            exit_code = 1;
        } else {
            char sql[256];
            int n = snprintf(sql, sizeof(sql), "SELECT %s FROM SYSCONFIG WHERE ID = 1;", argv[2]);
            if (n < 0 || (size_t)n >= sizeof(sql)) {
                fprintf(stderr, "Column name too long\n");
                exit_code = 1;
            } else {
                rc = s_exec(db, sql, print_callback, NULL, &errmsg);
                if (rc != SQLITE_OK) {
                    fprintf(stderr, "SQL error: %s\n", errmsg ? errmsg : "unknown");
                    exit_code = 1;
                }
            }
        }
    } else {
        const char *sql = "SELECT DSD_MODE, OUT_DEV, VOLUME, WORK_MODE, VOL_MODE FROM SYSCONFIG WHERE ID = 1;";
        rc = s_exec(db, sql, print_callback, NULL, &errmsg);
        if (rc != SQLITE_OK) {
            fprintf(stderr, "SQL error: %s\n", errmsg ? errmsg : "unknown");
            exit_code = 1;
        }
    }

    if (errmsg && s_free) s_free(errmsg);
    s_close(db);
    dlclose(lib);
    return exit_code;
}
