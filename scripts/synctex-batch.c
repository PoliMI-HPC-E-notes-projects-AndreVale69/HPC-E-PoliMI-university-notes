/* Optional batch query adapter for the upstream SyncTeX parser.
 * Link against a matching, locally built TeX Live libsynctex.
 * The output deliberately matches the installed CLI's query fields.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <limits.h>
#include <locale.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "synctex_parser.h"

static int integer(const char *s, int *out) {
    char *end;
    errno = 0;
    long n = strtol(s, &end, 10);
    if (errno || end == s || *end || n < 0 || n > INT_MAX) return 0;
    *out = (int)n;
    return 1;
}

static int coordinate(const char *s, float *out) {
    char *end;
    errno = 0;
    float n = strtof(s, &end);
    if (errno || end == s || *end || !isfinite(n)) return 0;
    *out = n;
    return 1;
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "Usage: %s OUTPUT.pdf < queries.tsv\n", argv[0]);
        return 2;
    }
    setlocale(LC_NUMERIC, "C");
    synctex_scanner_p scanner = synctex_scanner_new_with_output_file(argv[1], NULL, 1);
    if (!scanner) {
        fprintf(stderr, "Cannot open SyncTeX map for %s\n", argv[1]);
        return 1;
    }

    char *line = NULL;
    size_t capacity = 0, index = 0;
    ssize_t length;
    int rc = 0;
    while ((length = getline(&line, &capacity, stdin)) >= 0) {
        if (length && line[length - 1] == '\n') line[--length] = '\0';
        if (length && line[length - 1] == '\r') line[--length] = '\0';
        if (strlen(line) != (size_t)length) { rc = 2; break; }
        char *fields[4] = {line, NULL, NULL, NULL};
        int count = 1;
        for (char *p = line; *p; ++p) {
            if (*p == '\t') {
                if (count == 4) { count = 5; break; }
                *p = '\0';
                fields[count++] = p + 1;
            }
        }
        if (count != 4) { rc = 2; break; }
        int a, b;
        float x, y;
        int view = !strcmp(fields[0], "V");
        if (view) {
            if (!integer(fields[1], &a) || !integer(fields[2], &b) || !*fields[3]) {
                rc = 2; break;
            }
            synctex_display_query(scanner, fields[3], a, b, 0);
        } else if (!strcmp(fields[0], "E")) {
            if (!integer(fields[1], &a) || a == 0 ||
                !coordinate(fields[2], &x) || !coordinate(fields[3], &y)) {
                rc = 2; break;
            }
            synctex_edit_query(scanner, a, x, y);
        } else { rc = 2; break; }

        printf("BEGIN %zu\n", index);
        synctex_node_p node = synctex_scanner_next_result(scanner);
        if (node) {
            /* The upstream CLI uses the first reverse result's input name
             * for all subsequent results of that query. Preserve that
             * observable behavior for comparison with the CLI oracle. */
            const char *input = view ? NULL : synctex_scanner_get_name(scanner, synctex_node_tag(node));
            if (view || input) {
                puts("SyncTeX result begin");
                do {
                    if (view) {
                        printf("Output:%s\nPage:%i\nx:%f\ny:%f\nh:%f\nv:%f\nW:%f\nH:%f\n",
                               argv[1], synctex_node_page(node),
                               synctex_node_visible_h(node), synctex_node_visible_v(node),
                               synctex_node_box_visible_h(node),
                               synctex_node_box_visible_v(node) + synctex_node_box_visible_depth(node),
                               synctex_node_box_visible_width(node),
                               synctex_node_box_visible_height(node) + synctex_node_box_visible_depth(node));
                    } else {
                        printf("Output:%s\nInput:%s\nLine:%i\nColumn:%i\n",
                               argv[1], input, synctex_node_line(node), synctex_node_column(node));
                    }
                } while ((node = synctex_scanner_next_result(scanner)));
                puts("SyncTeX result end");
            }
        }
        printf("END %zu\n", index++);
    }
    if (ferror(stdin) || ferror(stdout)) rc = 1;
    if (rc) fprintf(stderr, "Invalid or failed batch query at index %zu\n", index);
    free(line);
    synctex_scanner_free(scanner);
    return rc;
}
