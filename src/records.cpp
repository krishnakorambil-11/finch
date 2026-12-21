#include "records.h"

#include <unordered_set>
#include <utility>

#include "coding.h"

namespace lsm {
namespace {

// Words so common that searching for them finds everything.
const std::unordered_set<std::string_view> kCommonWords = {
    "a",    "an",   "and",  "are", "as",   "at",   "be",   "but",  "by",
    "do",   "for",  "from", "had", "has",  "have", "he",   "if",   "in",
    "is",   "it",   "its",  "no",  "not",  "of",   "on",   "or",   "so",
    "that", "the",  "then", "there", "this", "to", "was",  "we",   "were",
    "what", "when", "which", "will", "with", "you"};

}  // namespace

std::string EncodeFields(const Fields& fields) {
  std::string encoded;
  for (const auto& [name, value] : fields) {
    PutString(encoded, name);
    PutString(encoded, value);
  }
  return encoded;
}

bool DecodeFields(std::string_view encoded, Fields& fields) {
  fields.clear();
  while (!encoded.empty()) {
    std::string_view name;
    std::string_view value;
    if (!GetString(encoded, name) || !GetString(encoded, value)) return false;
    fields.emplace(name, value);
  }
  return true;
}

std::vector<std::string> Words(std::string_view text) {
  std::vector<std::string> words;
  std::set<std::string> seen;
  std::string word;
  const auto finish = [&] {
    if (word.size() >= 2 && word.size() <= 40 && !kCommonWords.contains(word) &&
        seen.insert(word).second) {
      words.push_back(word);
    }
    word.clear();
  };
  for (const char c : text) {
    if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) {
      word.push_back(c);
    } else if (c >= 'A' && c <= 'Z') {
      word.push_back(static_cast<char>(c - 'A' + 'a'));
    } else {
      finish();
    }
  }
  finish();
  return words;
}

std::vector<std::string> FieldWords(const Fields& fields, std::size_t max) {
  std::vector<std::string> words;
  std::set<std::string> seen;
  for (const auto& [name, value] : fields) {
    for (std::string& word : Words(value)) {
      if (words.size() == max) return words;
      if (seen.insert(word).second) words.push_back(std::move(word));
    }
  }
  return words;
}

Status FindInIndex(const Engine& engine, std::string_view index_prefix,
                   const std::vector<std::string>& words,
                   std::set<std::string>& ids) {
  ids.clear();
  // The ids for each word, kept only while every word so far has them.
  for (std::size_t i = 0; i < words.size(); ++i) {
    const std::string prefix = std::string(index_prefix) + words[i] + "/";
    std::set<std::string> with_word;
    Status status =
        engine.Scan(prefix, [&](std::string_view key, std::string_view) {
          const std::string id(key.substr(prefix.size()));
          if (i == 0 || ids.contains(id)) with_word.insert(id);
          return true;
        });
    if (!status.ok()) return status;
    ids = std::move(with_word);
    if (ids.empty()) return Status::Ok();
  }
  return Status::Ok();
}

}  // namespace lsm
