#include <iostream>
#include <fstream>
#include <iomanip>

#include "sqlite3.h"

using namespace std;

string data_location("../");

typedef struct {
    double t0;
    double t1;
    unsigned long N0;
    unsigned long N1;
} __attribute__ ((packed)) block_header;

typedef struct {
    unsigned long z1;
    unsigned int z2;
    unsigned char z3;
} __attribute__ ((packed)) zero_difference;

int main() {
    cout << setprecision(17);
    ifstream filelist("filelist");
    string s;

    sqlite3 * db;
    int rc;

    rc = sqlite3_open("index.db", &db);
    if(rc) {
        cout << "error opening" << endl;
        return -1;
    }
    rc = sqlite3_exec(db, "create table zero_index(t REAL, N INTEGER, filename TEXT, offset INTEGER, block_number INTEGER, PRIMARY KEY (t));", NULL, NULL, NULL);
    if(rc) {
        cout << "error creating table" << endl;
        return -1;
    }
    rc = sqlite3_exec(db, "create index N_index on zero_index (N)", NULL, NULL, NULL);
    if(rc) {
        cout << "error creating index" << endl;
        return -1;
    }

    sqlite3_stmt * insert_statement;
    rc = sqlite3_prepare_v2(db, "INSERT INTO zero_index VALUES (?, ?, ?, ?, ?)", -1, &insert_statement, NULL);
    if(rc) {
        cout << "error preparing statement" << endl;
        return -1;
    }

    unsigned long number_of_blocks=0,n=0;
    //unsigned long zerocount = 0;
    //unsigned long histcount = 0;

    unsigned long count = 0;
    unsigned long filenumber = 0;

    //sqlite3_exec(db, "BEGIN TRANSACTION", NULL, NULL, NULL);

    while(!filelist.eof()) {
        filenumber++;
        cout << filenumber << endl;
        filelist >> s;
	//cout << s << " ";
        if(filelist.eof()) {
            //sqlite3_exec(db, "END TRANSACTION", NULL, NULL, NULL);
            break;
        }
	//printf("file number:%lu\n",filenumber);
        string infile_location = data_location + s;
        ifstream infile(infile_location.c_str());

        block_header header{};

        infile.read((char*)(&number_of_blocks), sizeof(number_of_blocks));

	infile.read((char*)(&header), sizeof(header));
	number_of_blocks=header.N0;
        cout<<"nbs:"<<number_of_blocks<<endl;

        for(n = 0; n < number_of_blocks; n++) {
        	cout<<"test"<<endl;
	    	unsigned long pos = infile.tellg();
            rc = sqlite3_bind_double(insert_statement, 1, header.t0);
            if(rc) {
                cout << "error 1" << endl;
                return -1;
            }
            rc = sqlite3_bind_int64(insert_statement, 2, header.N0);
            if(rc) {
                cout << "error 2" << endl;
                return -1;
            }
            rc = sqlite3_bind_text(insert_statement, 3, s.c_str(), -1, SQLITE_STATIC);
            if(rc) {
                cout << "error 3" << endl;
                return -1;
            }
            rc = sqlite3_bind_int64(insert_statement, 4, pos);
            if(rc) {
                cout << "error 4" << endl;
                return -1;
            }
            rc = sqlite3_bind_int64(insert_statement, 5, n);
            if(rc) {
                cout << "error 7" << endl;
                return -1;
            }
            rc = sqlite3_step(insert_statement);
            if(rc) {
                if(rc != SQLITE_DONE) {
                    cout << header.t0 << " " << header.N0 << " " << s << " " << pos << endl;
                    cout << "error 5: " << rc << endl;
                    return -1;
                }
            }
            rc = sqlite3_reset(insert_statement);
            if(rc) {
                cout << "error 6" << endl;
                return -1;
            }
            //cout << filenumber << " " << s << " " << pos << " " << header.t0 << " " << header.N0 << endl;
            infile.seekg(sizeof(zero_difference) * (header.N1 - header.N0), std::ios_base::cur);
            count++;
            if(count == 100) {
                count = 0;
                sqlite3_exec(db, "COMMIT", NULL, NULL, NULL);
                //sqlite3_exec(db, "END TRANSACTION", NULL, NULL, NULL);
                //sqlite3_exec(db, "BEGIN TRANSACTION", NULL, NULL, NULL);
            }
        }

    }

}
