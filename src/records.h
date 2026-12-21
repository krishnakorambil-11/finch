// What the debug history and the commit store share: records as named
// fields, and a keyword index to find them by.
//
// An index entry is a key with an empty value:
//
//   <index prefix><word>/<id>
//
// so every id with a word is one prefix scan away, in id order.
#pragma once

#include <cstddef>
#include <map>
#include <set>
#include <string>
#include <string_view>
#include <vector>

#include "engine.h"
#include "status.h"

namespace lsm {

// A record's contents, by field name: error, cause, fix, repo, and so on.
using Fields = std::map<std::string, std::string>;

std::string EncodeFields(const Fields& fields);
bool DecodeFields(std::string_view encoded, Fields& fields);

// The words text is indexed under: lowercase runs of letters and digits, 2 to
// 40 characters long, without very common words. Each once, in order of
// first appearance.
std::vector<std::string> Words(std::string_view text);

// The words of every field, each once, at most `max` of them.
std::vector<std::string> FieldWords(const Fields& fields, std::size_t max);

// The ids under `index_prefix` that have every word in `words`. Each word is
// looked up separately, so a change made meanwhile may be seen for some words
// and not others.
Status FindInIndex(const Engine& engine, std::string_view index_prefix,
                   const std::vector<std::string>& words,
                   std::set<std::string>& ids);

}  // namespace lsm
