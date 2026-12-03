#include <sqlite3.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;

struct IndexRow {
    double t;
    std::uint64_t N;
    std::string filename;
    std::uint64_t offset;
    std::uint64_t block_number;
};

// Python 文件格式使用本机字节序；常见的 x86/x64 平台为 little-endian。
// 这里显式按 little-endian 读取，以匹配这些平台生成的数据文件。
static bool read_u64_le(std::istream& in, std::uint64_t& value) {
    unsigned char bytes[8];
    if (!in.read(reinterpret_cast<char*>(bytes), sizeof(bytes))) {
        return false;
    }

    value = 0;
    for (unsigned int i = 0; i < 8; ++i) {
        value |= static_cast<std::uint64_t>(bytes[i]) << (8 * i);
    }
    return true;
}

static bool read_double_le(std::istream& in, double& value) {
    std::uint64_t bits;
    if (!read_u64_le(in, bits)) {
        return false;
    }

    static_assert(sizeof(double) == sizeof(bits), "Unexpected double size");
    std::memcpy(&value, &bits, sizeof(value));
    return true;
}

static bool fits_sqlite_integer(std::uint64_t value) {
    return value <= static_cast<std::uint64_t>(
        std::numeric_limits<sqlite3_int64>::max());
}

// 尝试解析一个 Platt 零点数据文件。
// 每个块的文件布局为：
//   double t0, double t1, uint64 Nt0, uint64 Nt1,
//   (Nt1 - Nt0) 个 13 字节零点数据项。
static bool parse_data_file(const fs::path& path,
    const std::string& relative_name,
    std::vector<IndexRow>& rows) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        return false;
    }

    std::error_code ec;
    const auto file_size = fs::file_size(path, ec);
    if (ec || file_size < 8) {
        return false;
    }

    std::uint64_t number_of_blocks;
    if (!read_u64_le(in, number_of_blocks)) {
        return false;
    }

    // 每个块至少需要 32 字节块头；先排除不可能是数据文件的情况。
    if (number_of_blocks > (file_size - 8) / 32) {
        return false;
    }

    std::vector<IndexRow> file_rows;
    file_rows.reserve(static_cast<std::size_t>(
        std::min<std::uint64_t>(number_of_blocks, 1000000)));

    for (std::uint64_t block = 0; block < number_of_blocks; ++block) {
        const auto position = in.tellg();
        if (position < 0) {
            return false;
        }
        const auto offset = static_cast<std::uint64_t>(position);

        double t0, t1;
        std::uint64_t Nt0, Nt1;
        if (!read_double_le(in, t0) ||
            !read_double_le(in, t1) ||
            !read_u64_le(in, Nt0) ||
            !read_u64_le(in, Nt1)) {
            return false;
        }

        if (!std::isfinite(t0) || !std::isfinite(t1) ||
            t1 < t0 || Nt1 < Nt0 ||
            !fits_sqlite_integer(Nt0) ||
            !fits_sqlite_integer(offset) ||
            !fits_sqlite_integer(block)) {
            return false;
        }

        file_rows.push_back(
            IndexRow{ t0, Nt0, relative_name, offset, block });

        const std::uint64_t zero_count = Nt1 - Nt0;
        if (zero_count > (file_size / 13)) {
            return false;
        }

        const std::uint64_t data_bytes = zero_count * 13;
        const auto data_start = in.tellg();
        if (data_start < 0 ||
            static_cast<std::uint64_t>(data_start) > file_size ||
            data_bytes > file_size - static_cast<std::uint64_t>(data_start)) {
            return false;
        }

        in.seekg(static_cast<std::streamoff>(data_bytes), std::ios::cur);
        if (!in) {
            return false;
        }
    }

    rows.insert(rows.end(), file_rows.begin(), file_rows.end());
    return !file_rows.empty();
}

static void check_sqlite(int rc, sqlite3* db, const char* operation) {
    if (rc != SQLITE_OK) {
        throw std::runtime_error(
            std::string(operation) + ": " + sqlite3_errmsg(db));
    }
}

int main(int argc, char* argv[]) {
    if (argc < 2 || argc > 3) {
        std::cerr << "Usage: " << argv[0]
            << " <data-directory> [index.db]\n";
        return 2;
    }

    try {
        const fs::path data_dir = fs::absolute(argv[1]).lexically_normal();
        const fs::path db_path = argc == 3
            ? fs::absolute(argv[2]).lexically_normal()
            : (data_dir / "index.db").lexically_normal();

        if (!fs::is_directory(data_dir)) {
            throw std::runtime_error(
                "Data directory does not exist: " + data_dir.string());
        }

        std::vector<fs::path> files;
        for (const auto& entry :
            fs::recursive_directory_iterator(data_dir)) {
            if (!entry.is_regular_file()) {
                continue;
            }

            const fs::path candidate =
                fs::absolute(entry.path()).lexically_normal();
            if (candidate == db_path) {
                continue;
            }
            files.push_back(entry.path());
        }

        std::sort(files.begin(), files.end());
        std::size_t total_rows = 0;
        std::size_t skipped = 0;

        sqlite3* db = nullptr;
        const int open_rc = sqlite3_open(db_path.string().c_str(), &db);
        if (open_rc != SQLITE_OK) {
            const std::string message =
                db ? sqlite3_errmsg(db) : "could not allocate SQLite handle";
            if (db) {
                sqlite3_close(db);
            }
            throw std::runtime_error("Cannot open database: " + message);
        }

        try {
            check_sqlite(sqlite3_exec(db, "BEGIN TRANSACTION;", nullptr,
                nullptr, nullptr),
                db, "Begin transaction");

            check_sqlite(sqlite3_exec(
                db,
                "DROP TABLE IF EXISTS zero_index;"
                "CREATE TABLE zero_index ("
                "  t REAL NOT NULL,"
                "  N INTEGER NOT NULL,"
                "  filename TEXT NOT NULL,"
                "  offset INTEGER NOT NULL,"
                "  block_number INTEGER NOT NULL"
                ");"
                "CREATE INDEX zero_index_t ON zero_index(t);"
                "CREATE INDEX zero_index_N ON zero_index(N);",
                nullptr, nullptr, nullptr),
                db, "Create zero_index table");

            sqlite3_stmt* stmt = nullptr;
            check_sqlite(sqlite3_prepare_v2(
                db,
                "INSERT INTO zero_index "
                "(t, N, filename, offset, block_number) "
                "VALUES (?, ?, ?, ?, ?);",
                -1, &stmt, nullptr),
                db, "Prepare insert");
            for (const auto& path : files) {
                const std::string relative_name =
                    path.lexically_relative(data_dir).generic_string();
                std::vector<IndexRow> rows;

                if (!parse_data_file(path, relative_name, rows)) {
                    ++skipped;
                    std::cerr << "Skipping non-data or invalid file: "
                        << path << '\n';
                    continue;
                }
                total_rows += rows.size();
                for (const auto& row : rows) {
                    sqlite3_bind_double(stmt, 1, row.t);
                    sqlite3_bind_int64(stmt, 2,
                        static_cast<sqlite3_int64>(row.N));
                    sqlite3_bind_text(stmt, 3, row.filename.c_str(), -1,
                        SQLITE_TRANSIENT);
                    sqlite3_bind_int64(stmt, 4,
                        static_cast<sqlite3_int64>(row.offset));
                    sqlite3_bind_int64(
                        stmt, 5, static_cast<sqlite3_int64>(row.block_number));

                    const int step_rc = sqlite3_step(stmt);
                    if (step_rc != SQLITE_DONE) {
                        const std::string message = sqlite3_errmsg(db);
                        sqlite3_finalize(stmt);
                        throw std::runtime_error("Insert failed: " + message);
                    }

                    sqlite3_reset(stmt);
                    sqlite3_clear_bindings(stmt);
                }

                std::cout << relative_name << " done." << std::endl;
            }


            sqlite3_finalize(stmt);

            check_sqlite(sqlite3_exec(db, "COMMIT;", nullptr, nullptr, nullptr),
                db, "Commit transaction");
        }
        catch (...) {
            sqlite3_exec(db, "ROLLBACK;", nullptr, nullptr, nullptr);
            sqlite3_close(db);
            throw;
        }

        sqlite3_close(db);

        std::cout << "Created " << db_path << " with " << total_rows
            << " index entries";
        if (skipped != 0) {
            std::cout << " (" << skipped << " files skipped)";
        }
        std::cout << ".\n";
    }
    catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << '\n';
        return 1;
    }

    return 0;
}
